"""Offline analysis inspection and stable, optionally recovery-scoped cache identities."""

import hashlib
from dataclasses import replace
from pathlib import Path

from .images import prepared_png, preprocess
from .inputs import safe_path
from .models import TextBatch, VisualBatch
from .provider import LEGACY_PRIMARY, PRIMARY_MODEL, T8_PRIMARY, ProviderFailure, analysis_body
from .receipts import same_source
from .storage import digest


def outcome_unknown(record: dict) -> bool:
    if "result" in record or record.get("terminal_http_status") or not record.get("attempts"):
        return False
    if record.get("in_flight"):
        return True
    if record.get("confirmed_retry"):
        return False
    history = record.get("failure_history") or []
    last = history[-1] if history else {}
    return not (
        last.get("attempt") == record["attempts"]
        and (
            last.get("http_status")
            or last.get("confirmed_failure")
            or last.get("code")
            in {
                "analysis_json_validation_failed",
                "analysis_schema_validation_failed",
                "analysis_identity_validation_failed",
            }
        )
    )


class AnalysisFailure(ProviderFailure):
    def __init__(self, kind: str, key: str, record: dict):
        fallback_code = (
            "analysis_http_failure"
            if record.get("terminal_http_status")
            else "analysis_retry_exhausted"
            if record["attempts"] >= 6
            else "analysis_previous_attempt_failed"
        )
        attempts = record["attempts"]
        history = record.get("failure_history") or []
        last = history[-1] if history and history[-1].get("attempt") == attempts else {}
        terminal = record.get("terminal_http_status")
        http_status = terminal or last.get("http_status")
        self.diagnostic = {
            "phase": "analysis",
            "analysis_kind": kind,
            "cache_key": record.get("legacy_cache_key", key),
            "error_code": record.get("failure_code", fallback_code),
            "attempts": record["attempts"],
            "schema_errors": record.get("schema_errors", []),
            "model": last.get("model", record.get("model")),
            "http_status": http_status,
            "terminal_http": bool(terminal),
            "diagnostic_id": (
                last.get("diagnostic_id", record.get("diagnostic_id")) if http_status else None
            ),
            "recovery_action": "preflight_run_then_prepare_analysis_recovery",
        }
        if outcome_unknown(record):
            self.diagnostic.update(
                error_code="analysis_outcome_unknown",
                outcome_unknown=True,
                attempt_id=record["attempt_id"],
                model=record.get("model"),
                schema_errors=[],
                http_status=None,
                diagnostic_id=None,
                recovery_action="verify_analysis_outcome",
            )
            self.diagnostic["attempt_image_ids"] = [
                m["image_id"] for m in record.get("members", [])
            ] or record.get("image_ids", [])
            if record.get("recovery_thread_id"):
                self.diagnostic.update(
                    recovery_action="follow_recovery_run",
                    recovery_thread_id=record["recovery_thread_id"],
                )
            http_status = None
        http = f"HTTP {http_status}; " if http_status else ""
        super().__init__(
            f"LLM {http}analysis {kind} blocked; code={self.diagnostic['error_code']}; cache={key}"
        )


def analysis_key(
    settings, kind: str, batch: list[dict], schema: dict, model: str = PRIMARY_MODEL
) -> str:
    key = digest(
        {
            "version": 1,
            "body": analysis_body(model, kind, batch, schema, settings.max_output_tokens),
        }
    )
    scopes = [job.get("analysis_retry_scopes", {}).get(kind) for job in batch]
    return digest({"base": key, "recovery_scopes": scopes}) if any(scopes) else key


def contract_key(settings, kind, batch, schema, model=PRIMARY_MODEL):
    # Keep prompt, identity, order and retry scopes. Only the runtime token cap varies.
    return analysis_key(replace(settings, max_output_tokens=None), kind, batch, schema, model)


def member_matches(settings, row, job):
    """Use the same member identity for attribution and pending-intent lookup."""
    ids = row.get("image_ids", [])
    members = row.get("members", [])
    if not isinstance(ids, list) or not isinstance(members, list):
        raise UnverifiedHistory()
    for member in members:
        if not isinstance(member, dict) or not all(
            isinstance(member.get(k), str) for k in ("image_id", "sha256", "source")
        ):
            raise UnverifiedHistory()
        if member["sha256"] == job["sha256"] and same_source(
            settings.workspace, member["source"], job["source"]
        ):
            return True
    for iid in ids:
        if not isinstance(iid, str) or ":" not in iid:
            raise UnverifiedHistory()
        if iid == job["image_id"] or (
            iid.endswith(":" + job["sha256"][:16])
            and same_source(settings.workspace, iid.rsplit(":", 1)[0], job["source"])
        ):
            return True
    return False


def pending_attempt(settings, journal, kind, batch):
    """Check all intersecting requests, even across retry scopes and batch boundaries."""
    pending = dict(journal.records("analysis_pending"))
    # Earlier durable intents had member IDs but no independent index.
    for key, old in journal.legacy_intents(kind):
        if (
            old.get("analysis_kind") != kind
            or not outcome_unknown(old)
            or not (old.get("image_ids") or old.get("members"))
        ):
            continue
        token = old.get("attempt_id") or digest(
            [str(settings.workspace.resolve()), key, kind, old["attempts"], old.get("model")]
        )
        pending.setdefault(token, {**old, "cache_key": key})
    # Prefer the latest unresolved attempt to an older redirection.
    fallback = None
    for token, intent in pending.items():
        if intent.get("analysis_kind") != kind:
            continue
        for job in batch:
            if token in job.get("resolved_attempts", {}).get(kind, []):
                continue
            if not member_matches(settings, intent, job):
                continue
            found = {**intent, "attempt_id": token, "legacy_cache_key": intent["cache_key"]}
            resolution = journal.get("analysis_resolution", token)
            if not resolution:
                return found
            fallback = {**found, "recovery_thread_id": resolution["thread_id"]}
    return fallback


class UnverifiedHistory(ProviderFailure):
    diagnostic = {
        "phase": "analysis",
        "error_code": "unverified_analysis_history",
        "recovery_action": "verify_original_analysis_settings",
    }

    def __init__(self):
        super().__init__(
            "Cannot verify historical analysis. Restore original token limit and check offline"
        )


def freeze_evidence(settings, journal, job, views):
    """Bind historical single-image cache identities before changing scopes or caps."""
    proofs = dict(job.get("analysis_evidence", {}))
    for kind, view in views.items():
        key = view["cache_key"]
        record = journal.get("llm", key)
        if not record or key in proofs:
            continue
        schema = (TextBatch if kind == "text" else VisualBatch).model_json_schema()
        stable = contract_key(settings, kind, [job], schema)
        binding = (
            journal.get("analysis_contract", stable)
            or journal.get(
                "analysis_contract", contract_key(settings, kind, [job], schema, T8_PRIMARY)
            )
            or {}
        )
        for cap in dict.fromkeys([settings.max_output_tokens, None, binding.get("tokens")]):
            cfg = replace(settings, max_output_tokens=cap)
            if any(
                analysis_key(cfg, kind, [job], schema, m) == key
                for m in (PRIMARY_MODEL, T8_PRIMARY, LEGACY_PRIMARY)
            ):
                proofs[key] = dict(
                    kind=kind,
                    canvas_model=job.get("canvas_model", ""),
                    tokens=cap,
                    contract=stable,
                    scope=job.get("analysis_retry_scopes", {}).get(kind),
                    members=[job["image_id"]],
                    attempts=record["attempts"],
                    attempt_id=view.get("attempt_id"),
                    record_digest=digest(record),
                )
                break
    return proofs


def verified_evidence(settings, journal, job):
    for key, proof in job.get("analysis_evidence", {}).items():
        kind = proof["kind"]
        schema = (TextBatch if kind == "text" else VisualBatch).model_json_schema()
        original = {**job, "analysis_retry_scopes": {kind: proof["scope"]}}
        if proof.get("canvas_model", job.get("canvas_model", "")) != job.get("canvas_model", ""):
            # Validate the saved request against the actual prior padding, never a new URL.
            original = prepare_reference(
                settings.workspace,
                {**original, "canvas_model": proof["canvas_model"]},
                readonly=True,
            )
        cfg = replace(settings, max_output_tokens=proof["tokens"])
        if (
            proof["members"] != [job["image_id"]]
            or proof["contract"]
            not in {
                contract_key(cfg, kind, [original], schema, m) for m in (PRIMARY_MODEL, T8_PRIMARY)
            }
            or not any(
                analysis_key(cfg, kind, [original], schema, m) == key
                for m in (PRIMARY_MODEL, T8_PRIMARY, LEGACY_PRIMARY)
            )
        ):
            raise UnverifiedHistory()
        record = journal.get("llm", key)
        if digest(record) != proof["record_digest"]:
            # A confirmed continuation may have advanced this same cache key.
            binding = journal.get("analysis_contract", proof["contract"])
            if (
                not binding
                or binding["key"] != key
                or not record
                or record["attempts"] <= proof["attempts"]
            ):
                raise UnverifiedHistory()
        yield key, proof


def historical_guard(settings, journal, batch, requested_kind):
    """Attribute sparse records by exact request keys, never by guesswork."""
    sparse = {}
    for key, row in journal.sparse_history():
        if row.get("image_ids") or row.get("members"):
            if not any(member_matches(settings, row, job) for job in batch):
                continue
            if outcome_unknown(row) and row.get("analysis_kind") in ("text", "visual"):
                # Only typed intents are guaranteed to be read by legacy_intents.
                continue
        sparse[key] = row
    if len(batch) == 1:
        for key, proof in verified_evidence(settings, journal, batch[0]):
            if key in sparse and (
                not outcome_unknown(sparse[key])
                or proof["attempt_id"]
                in batch[0].get("resolved_attempts", {}).get(proof["kind"], [])
            ):
                sparse.pop(key)
    if not sparse:
        return
    manifests = dict(journal.records("manifest"))
    # A job-level key narrows the possible owners, but cannot prove the old token cap.
    owners: dict[str, set[str]] = {}
    for ref, result in journal.records("job_result"):
        key = result.get("cache_key")
        if key not in sparse:
            continue
        tid, _, index = ref.rpartition(":")
        jobs = manifests.get(tid, {}).get("jobs", [])
        if index.isdecimal() and int(index) < len(jobs) and manifests[tid].get("version") == 2:
            origin = jobs[int(index)]
            owners.setdefault(key, set()).add(origin["source"])
    for key, sources in owners.items():
        if len(sources) == 1 and all(
            not same_source(settings.workspace, next(iter(sources)), item["source"])
            for item in batch
        ):
            sparse.pop(key)
    if not sparse:
        return
    inputs = {
        (j["image_id"], j.get("canvas_model"), digest(j.get("analysis_retry_scopes"))): j
        for j in batch
    }
    for manifest in manifests.values():
        if manifest.get("version") == 2:
            for job in manifest["jobs"]:
                inputs.setdefault(
                    (
                        job["image_id"],
                        job.get("canvas_model"),
                        digest(job.get("analysis_retry_scopes")),
                    ),
                    job,
                )
    scopes = (
        (settings, replace(settings, max_output_tokens=None))
        if settings.max_output_tokens
        else (settings,)
    )
    unresolved = None
    for original in inputs.values():
        try:
            job = (
                original
                if "transform" in original
                else prepare_reference(settings.workspace, original, readonly=True)
            )
        except (OSError, ValueError, KeyError):
            continue
        for kind, model in (("text", TextBatch), ("visual", VisualBatch)):
            schema = model.model_json_schema()
            for cfg in scopes:
                for primary in (LEGACY_PRIMARY, T8_PRIMARY, PRIMARY_MODEL):
                    key = analysis_key(cfg, kind, [job], schema, primary)
                    row = sparse.pop(key, None)
                    if row and kind == requested_kind and outcome_unknown(row):
                        token = row.get("attempt_id") or digest(
                            [
                                str(settings.workspace.resolve()),
                                key,
                                kind,
                                row["attempts"],
                                row.get("model"),
                            ]
                        )
                        for item in batch:
                            if (
                                item["sha256"] == job["sha256"]
                                and same_source(settings.workspace, item["source"], job["source"])
                                and token not in item.get("resolved_attempts", {}).get(kind, [])
                            ):
                                if unresolved and unresolved["attempt_id"] != token:
                                    raise UnverifiedHistory()
                                unresolved = {**row, "attempt_id": token, "legacy_cache_key": key}
                                resolution = journal.get("analysis_resolution", token)
                                if resolution:
                                    unresolved["recovery_thread_id"] = resolution["thread_id"]
                    if not sparse:
                        return unresolved
    if sparse:
        raise UnverifiedHistory()


def lookup_analysis(settings, journal, kind: str, batch: list[dict], schema: dict):
    """Read through the old key without changing legacy receipts or retry scopes."""
    key = analysis_key(settings, kind, batch, schema)
    historic = historical_guard(settings, journal, batch, kind)
    pending = pending_attempt(settings, journal, kind, batch)
    if historic:
        if pending and historic["attempt_id"] != pending["attempt_id"]:
            raise UnverifiedHistory()
        return key, historic
    if pending:
        return key, pending
    if len(batch) == 1 and kind in batch[0].get("verified_analysis", {}):
        return key, batch[0]["verified_analysis"][kind].copy()
    stable = contract_key(settings, kind, batch, schema)
    binding = journal.get("analysis_contract", stable)
    bound_model = PRIMARY_MODEL
    if not binding:
        bound_model = T8_PRIMARY
        binding = journal.get(
            "analysis_contract", contract_key(settings, kind, batch, schema, bound_model)
        )
    if binding:
        original = analysis_key(
            replace(settings, max_output_tokens=binding["tokens"]), kind, batch, schema, bound_model
        )
        if binding["key"] != original or not journal.get("llm", original):
            raise ValueError("Broken analysis contract binding")
        candidates = [original]
    else:
        candidates = [
            key,
            *[analysis_key(settings, kind, batch, schema, m) for m in (T8_PRIMARY, LEGACY_PRIMARY)],
        ]
        if len(batch) == 1:
            inherited = [
                k
                for k, v in verified_evidence(settings, journal, batch[0])
                if v["kind"] == kind
                and v["scope"] == batch[0].get("analysis_retry_scopes", {}).get(kind)
            ]
            if len(inherited) > 1:
                raise UnverifiedHistory()
            candidates = inherited + candidates
        if settings.max_output_tokens is not None:
            base = replace(settings, max_output_tokens=None)
            candidates.extend(
                [
                    stable,
                    *[
                        analysis_key(base, kind, batch, schema, m)
                        for m in (T8_PRIMARY, LEGACY_PRIMARY)
                    ],
                ]
            )
    for candidate in dict.fromkeys(candidates):
        current = journal.get("llm", candidate)
        if current is not None:
            if candidate != key:
                current["legacy_cache_key"] = candidate
            break
    else:
        offset = batch[0].get("analysis_retry_offsets", {}).get(kind, 0) if len(batch) == 1 else 0
        return key, {"attempts": offset, "confirmed_retry": True} if offset else {"attempts": 0}
    if outcome_unknown(current) and not current.get("attempt_id"):
        current["attempt_id"] = digest(
            [
                str(settings.workspace.resolve()),
                current.get("legacy_cache_key", key),
                kind,
                current["attempts"],
                current.get("model"),
            ]
        )
    return key, current


def check_pending(settings, journal, job):
    for kind, contract in (("text", TextBatch), ("visual", VisualBatch)):
        key, record = lookup_analysis(settings, journal, kind, [job], contract.model_json_schema())
        if outcome_unknown(record):
            raise AnalysisFailure(kind, key, record)


def prepare_reference(root: Path, job: dict, *, readonly: bool = False) -> dict:
    original = Path(job["path"]).read_bytes()
    if hashlib.sha256(original).hexdigest() != job["sha256"]:
        raise ValueError("Frozen reference changed")
    family = job.get("canvas_model", "")
    if readonly:
        transform, png = prepared_png(Path(job["path"]), family)
        return {**job, "transform": transform, "prepared_png": png}
    key = digest(
        {
            "image_id": job["image_id"],
            "sha256": job["sha256"],
            **({"family": family} if family else {}),
        }
    )
    target = safe_path(root, f".replicator/prepared-v2/{key}.png", exists=False)
    transform = preprocess(Path(job["path"]), target, family)
    return {**job, "transform": transform, "prepared_path": str(target)}


def inspect_analysis(settings, journal, job: dict, kind: str) -> tuple[dict, dict | None]:
    contract = TextBatch if kind == "text" else VisualBatch
    key, record = lookup_analysis(settings, journal, kind, [job], contract.model_json_schema())
    view = {
        "cache_key": record.get("legacy_cache_key", key),
        "attempts": record["attempts"],
    }
    if "continued_from" in record:
        view["continued_from"] = record["continued_from"]
    if "result" in record:
        try:
            parsed = contract.model_validate({"images": record["result"]})
            if [item.image_id for item in parsed.images] != [job["image_id"]]:
                raise ValueError("Cached analysis identity mismatch")
            return {**view, "status": "succeeded", "stale_error_marker": "error" in record}, (
                parsed.images[0].model_dump()
            )
        except ValueError:
            return {**view, "status": "invalid_cache", "error_code": "invalid_analysis_cache"}, None
    if outcome_unknown(record):
        return {
            **view,
            **AnalysisFailure(kind, key, record).diagnostic,
            "status": "outcome_unknown",
        }, None
    if record.get("error") or record.get("terminal_http_status") or record["attempts"] >= 6:
        resumable = not record.get("terminal_http_status") and record["attempts"] < 6
        return {
            **view,
            **AnalysisFailure(kind, key, record).diagnostic,
            "status": "retry_available" if resumable else "blocked",
            "recovery_action": "resume_original_run" if resumable else "prepare_analysis_recovery",
        }, None
    return {**view, "status": "analysis_required"}, None


def clear_analysis_error(record: dict) -> bool:
    fields = (
        "error",
        "failure_code",
        "error_type",
        "schema_errors",
        "terminal_http_status",
        "diagnostic_id",
    )
    removed = {key: record.pop(key) for key in fields if key in record}
    if removed:
        record.setdefault("failure_history", []).append({"legacy_error_cleared": True, **removed})
    return bool(removed)


def schema_locations(exc) -> list[dict]:
    allowed = {
        "images",
        "image_id",
        "texts",
        "scene",
        "content",
        "css",
        "box",
        "x",
        "y",
        "width",
        "height",
    }
    return [
        {
            "type": error["type"],
            "path": [
                part if isinstance(part, int) or part in allowed else "<field>"
                for part in error["loc"]
            ],
        }
        for error in exc.errors(include_input=False, include_context=False)
    ]
