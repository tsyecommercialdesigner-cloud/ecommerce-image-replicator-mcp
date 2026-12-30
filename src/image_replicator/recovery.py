"""Non-billable per-image preflight and auditable analysis recovery preparation."""

import copy
import hashlib
from pathlib import Path
from typing import get_args

from .analysis import UnverifiedHistory, freeze_evidence, inspect_analysis, prepare_reference
from .design import (
    CopyValidationError,
    check_known_prompt,
    effective_delta,
    generation_prompt,
    resolve_copy,
    resolve_design,
)
from .inputs import safe_path
from .models import REFERENCE_POLICY, ImageModel, old_provider
from .provider import ModelLimit, check_image_limits
from .receipts import conflict, legacy_conflicts, linked_image
from .storage import canonical, digest


class RecoveryRejected(ValueError):
    """Only fixed, credential-free remediation messages cross the tool boundary."""


def job_key(thread: str, index: int) -> str:
    return f"{thread}:{index}"


BROKEN = {
    "status": "blocked",
    "generation_status": "blocked",
    "phase": "analysis",
    "error_code": "broken_recovery_link",
    "recovery_action": "inspect_original_recovery_link",
}


def edge_at(journal, key):
    with journal.connect() as db:
        edges = [
            (kind, row["recovery_thread_id"])
            for kind in ("analysis_recovery_link", "migration_link")
            if (row := journal.read_object(db, kind, key)) is not None
        ]
    if len(edges) > 1:
        raise ValueError("Conflicting recovery edges")
    return edges[0] if edges else (None, None)


def _checked_target(settings, journal, manifest, index, expected=None):
    """Validate the per-image chain and return only a verified immediate hop."""
    original = manifest["jobs"][index]
    iid = original["image_id"]
    root = settings.workspace.resolve()
    start = manifest["thread_id"]

    def node(tid):
        if not isinstance(tid, str) or len(tid) != 64:
            raise ValueError("Invalid target identity")
        m = journal.get("manifest", tid)
        if (
            not m
            or m["thread_id"] != tid
            or digest({k: v for k, v in m.items() if k != "thread_id"}) != tid
            or m["version"] != 2
            or m.get("alignment_policy") != REFERENCE_POLICY
            or m["products"] != manifest["products"]
            or m["product_context"] != manifest["product_context"]
        ):
            raise ValueError("Invalid manifest")
        (pos,) = [i for i, j in enumerate(m["jobs"]) if j["image_id"] == iid]
        job = m["jobs"][pos]
        if any(job[k] != original[k] for k in ("sha256", "source", "path")):
            raise ValueError("Image mismatch")
        for item in [job, *m["products"]]:
            path = Path(item["path"])
            if (
                not path.is_relative_to(root / ".replicator" / "inputs")
                or hashlib.sha256(
                    safe_path(root, str(path.relative_to(root))).read_bytes()
                ).hexdigest()
                != item["sha256"]
            ):
                raise ValueError("Invalid frozen input")
        return m, pos

    def validated_edge(tid, pos):
        key = job_key(tid, pos)
        kind, dest = edge_at(journal, key)
        if any(target != dest for target in children.get(tid, set())):
            raise ValueError("Missing or conflicting forward edge")
        return kind, dest

    try:
        children: dict[str, set[str]] = {}
        manifests = dict(journal.records("manifest"))
        for child_id, child in manifests.items():
            parent_id = child.get("parent_thread_id")
            if not parent_id or child.get("version") != 2:
                continue
            for member in child["jobs"]:
                if (
                    member["image_id"] != iid
                    or (member.get("revision") or {}).get("parent_thread_id") == parent_id
                ):
                    continue
                source = parent_id
                migration = child.get("migration_sources", {}).get(iid)
                if (
                    migration
                    and manifests.get(parent_id, {}).get("options", {}).get("image_model")
                    != child["options"]["image_model"]
                ):
                    source = migration
                children.setdefault(source, set()).add(child_id)
        for table in ("analysis_recovery_request", "analysis_resolution"):
            for _, claim in journal.records(table):
                origin = claim.get("sources", {}).get(iid)
                if origin:
                    children.setdefault(origin, set()).add(claim["thread_id"])
        direct, target = validated_edge(start, index)
        if (
            direct is None
            and expected is None
            and (
                not manifest.get("parent_thread_id")
                or (original.get("revision") and not manifest.get("analysis_recovery"))
            )
        ):
            return {}
        if not journal.get("manifest", start) and not direct and not expected:
            return {}  # Offline preview of an uncommitted child.
        if expected and expected != target:
            # A parallel freeze may follow a resolved attempt without its own edge.
            if direct:
                return dict(BROKEN)
            dest, pos = node(expected)
            tokens = dest["jobs"][pos].get("resolved_attempts", {})
            if not any(
                (journal.get("analysis_resolution", token) or {}).get("thread_id") == expected
                for values in tokens.values()
                for token in values
            ):
                return dict(BROKEN)
            start = target = expected
        seen = set()
        tid = start
        while True:
            if tid in seen:
                return dict(BROKEN)
            seen.add(tid)
            current, pos = node(tid)
            parent = current.get("parent_thread_id")
            if not parent or (
                current["jobs"][pos].get("revision")
                and current["jobs"][pos]["revision"].get("parent_thread_id") == parent
            ):
                break
            migrating = (
                current.get("migration_sources", {}).get(iid)
                if not current["options"]["image_model"].startswith("gpt-image-2.5-")
                else None
            )
            # Later analysis children may inherit the migration metadata.
            pm, _ = node(parent)
            tid = (
                migrating
                if pm["options"]["image_model"] != current["options"]["image_model"]
                else parent
            )
        seen.clear()
        while True:
            if tid in seen:
                return dict(BROKEN)
            seen.add(tid)
            current, pos = node(tid)
            # Walk only verified nodes. Never forward past a damaged receipt.
            link, receipt = linked_image(journal, job_key(tid, pos))
            if link is not None and receipt is None:
                return damaged_receipt(tid, pos)
            kind, next_id = validated_edge(tid, pos)
            if not kind:
                break
            dest, di = node(next_id)
            parent = dest["parent_thread_id"]
            if dest.get("analysis_recovery", {}).get("parent_thread_id", parent) != parent:
                return dict(BROKEN)
            if kind == "migration_link":
                if (
                    dest["migration_sources"][iid] != tid
                    or parent not in seen
                    or not old_provider(current["options"]["image_model"])
                    or not (
                        dest["options"]["image_model"] in get_args(ImageModel)
                        or (
                            current["options"]["image_model"].startswith("gpt-image-2.5-")
                            and dest["options"]["image_model"].startswith("gpt-image-2.6-")
                        )
                    )
                ):
                    return dict(BROKEN)
            elif (
                parent != tid
                or current["options"]["image_model"] != dest["options"]["image_model"]
                or dest["jobs"][di].get("revision") != current["jobs"][pos].get("revision")
            ):
                return dict(BROKEN)
            tid = next_id
        if start not in seen:
            return dict(BROKEN)
        return (
            {"recovery_thread_id": target, "recovery_action": "follow_recovery_run"}
            if target
            else {}
        )
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError):
        return dict(BROKEN)


def migration_source(service, parent, image_id):
    """Follow image-specific recovery edges without changing the source lineage."""
    current = parent
    seen: set[str] = set()
    # Start at the first analysis ancestor even when called on a recovery child.
    while current.get("parent_thread_id"):
        node = current["jobs"][service.image_index(current, image_id)]
        if node.get("revision") and not current.get("analysis_recovery"):
            break
        tid = current["thread_id"]
        if tid in seen:
            raise RecoveryRejected("Cyclic recovery parent")
        seen.add(tid)
        try:
            ancestor = service.manifest(current["parent_thread_id"])
            position = service.image_index(ancestor, image_id)
        except (ValueError, KeyError) as exc:
            raise RecoveryRejected("Missing analysis recovery parent or parent image") from exc
        if ancestor["options"]["image_model"] != current["options"]["image_model"]:
            # A verified prior 2.5 -> 2.6 transition begins a new analysis lineage.
            if checked_target(
                service.settings, service.journal, current, service.image_index(current, image_id)
            ).get("error_code"):
                raise RecoveryRejected("broken_recovery_link: inspect original migration")
            break
        edge = service.journal.get(
            "analysis_recovery_link", job_key(ancestor["thread_id"], position)
        )
        if (
            not edge
            or edge.get("recovery_thread_id") != tid
            or ancestor["thread_id"] != current["parent_thread_id"]
        ):
            raise RecoveryRejected("Missing or conflicting recovery backlink")
        current = ancestor
    seen.clear()
    root = service.settings.workspace.resolve()
    original = parent["jobs"][service.image_index(parent, image_id)]
    while True:
        thread = current["thread_id"]
        if (
            thread in seen
            or thread != digest({k: v for k, v in current.items() if k != "thread_id"})
            or current.get("alignment_policy") != REFERENCE_POLICY
            or current["version"] != 2
        ):
            raise RecoveryRejected("Invalid or cyclic migration chain")
        seen.add(thread)
        index = service.image_index(current, image_id)
        job = current["jobs"][index]
        if (
            current["products"] != parent["products"]
            or current["product_context"] != parent["product_context"]
            or current["options"]["image_model"] != parent["options"]["image_model"]
            or any(job[k] != original[k] for k in ("source", "sha256", "path"))
        ):
            raise RecoveryRejected("Migration identity or contract mismatch")
        for item in [job, *current["products"]]:
            path = Path(item["path"])
            if not path.is_relative_to(root / ".replicator" / "inputs"):
                raise RecoveryRejected("Migration workspace mismatch")
            frozen = safe_path(root, str(path.relative_to(root)))
            if hashlib.sha256(frozen.read_bytes()).hexdigest() != item["sha256"]:
                raise RecoveryRejected("Migration input digest mismatch")
        key = job_key(thread, index)
        link, receipt = linked_image(service.journal, key)
        if link is not None:
            if (
                not receipt
                or receipt.get("status") != "new"
                or receipt.get("attempts")
                or receipt.get("task_id")
            ):
                if not receipt:
                    raise RecoveryRejected(
                        "missing_image_receipt: inspect original image operation"
                    )
                raise RecoveryRejected("Reconcile existing image receipt before migration")
        if (service.journal.get("job_result", key) or {}).get("artifact"):
            raise RecoveryRejected("Preserve generated image")
        edge = service.journal.get("analysis_recovery_link", key)
        if not edge:
            return current, index
        try:
            current = service.manifest(edge["recovery_thread_id"])
        except (KeyError, ValueError) as exc:
            raise RecoveryRejected("Broken recovery chain") from exc
        if (
            current.get("parent_thread_id") != thread
            or current["thread_id"] != edge["recovery_thread_id"]
        ):
            raise RecoveryRejected("Recovery parent mismatch")


def damaged_receipt(tid, index):
    return dict(
        status="blocked",
        generation_status="blocked",
        phase="image_receipt",
        error_code="missing_image_receipt",
        conflict_thread_id=tid,
        conflict_index=index,
        recovery_action="resume_or_reconcile_original_image_operation",
    )


def checked_target(settings, journal, manifest, index, expected=None):
    """Shared per-image gate. Only the owner may resume a valid existing operation."""
    tid = manifest["thread_id"]
    key = job_key(tid, index)
    link, receipt = linked_image(journal, key)
    if link is not None and receipt is None:
        return damaged_receipt(tid, index)
    if manifest.get("version") == 1 and receipt and index in legacy_conflicts(journal, manifest):
        return dict(
            status="blocked",
            generation_status="blocked",
            error_code="legacy_receipt_conflict",
            conflict_thread_id=tid,
            conflict_index=index,
            recovery_action="inspect_original_operation_before_retry",
        )
    if manifest.get("version") == 2:
        redirect = _checked_target(settings, journal, manifest, index, expected)
        if redirect:
            return redirect
    if not receipt or receipt["status"] == "new":
        problem = conflict(
            settings.workspace,
            journal,
            manifest["jobs"][index]["source"],
            tid,
            (link or {}).get("key"),
        )
        if problem:
            return {
                **problem,
                "status": "blocked",
                "generation_status": "blocked",
                "phase": "image_receipt",
            }
    return {}


def recovery_barrier(settings, journal, manifest, index):
    thread = manifest["thread_id"]
    key = job_key(thread, index)
    saved = journal.get("job_result", key) or {}
    redirected = checked_target(settings, journal, manifest, index)
    if redirected:
        return {"status": "recovery_prepared", **redirected}
    if saved.get("generation_status") == "generated" or saved.get("artifact"):
        return {"status": "generated_preserved", "artifact": saved.get("artifact")}
    link, receipt = linked_image(journal, key)
    if receipt and not (
        old_provider(manifest["options"]["image_model"])
        and receipt["status"] == "new"
        and not receipt.get("task_id")
        and not receipt.get("attempts")
    ):
        return {
            "status": "image_operation_exists",
            "recovery_action": "inspect_original_t8_receipt"
            if old_provider(manifest["options"]["image_model"])
            and receipt["status"] != "downloaded"
            else "resume_or_reconcile_original_image_operation",
        }
    if saved.get("phase") not in {
        None,
        "analysis",
        "copy_preflight",
        "resolve_design",
        "design_preflight",
    }:
        return {
            "status": "blocked",
            "phase": saved["phase"],
            "error_code": "outside_analysis_recovery",
            "recovery_action": "inspect_frozen_inputs_and_preprocess"
            if saved["phase"] == "preprocess"
            else "inspect_original_operation_before_retry",
        }
    return None


def preflight(settings, journal, manifest: dict, image_ids: list[str] | None = None) -> dict:
    if manifest.get("alignment_policy") != REFERENCE_POLICY or manifest["version"] != 2:
        raise RecoveryRejected("Preflight/recovery requires a reference-first v2 run")
    selected = (
        set(image_ids) if image_ids is not None else {j["image_id"] for j in manifest["jobs"]}
    )
    if (
        not selected
        or (image_ids is not None and len(selected) != len(image_ids))
        or not selected <= {j["image_id"] for j in manifest["jobs"]}
    ):
        raise RecoveryRejected("Select unique image IDs from the frozen run")
    jobs = []
    for index, original in enumerate(manifest["jobs"]):
        if original["image_id"] not in selected:
            continue
        row = {"image_id": original["image_id"], "index": index}
        problem = recovery_barrier(settings, journal, manifest, index)
        if problem:
            jobs.append({**row, **problem})
            continue
        try:
            job = prepare_reference(settings.workspace, original, readonly=True)
            family = manifest["options"]["image_model"]
            check_image_limits(family, job, manifest["products"])
            delta = effective_delta(manifest["product_context"], job["delta"])
            views: dict[str, dict] = {}
            results: dict[str, dict | None] = {}
            for kind, field in (("text", "texts"), ("visual", "scene")):
                views[kind], results[kind] = inspect_analysis(settings, journal, job, kind)
                if delta[field] is not None and views[kind]["status"] != "outcome_unknown":
                    views[kind] = {"status": "provided"}
                    results[kind] = {field: delta[field]}
            row.update(
                analysis=views,
                delta=original["delta"],
                effective_delta=delta,
                replacement_rule_source=(
                    "job.delta.text_replacements"
                    if original["delta"].get("text_replacements") is not None
                    else "product_context.defaults.text_replacements"
                ),
            )
            text = results["text"]
            if (text is None or results["visual"] is None) and not any(
                v["status"] in {"outcome_unknown", "blocked", "invalid_cache"}
                for v in views.values()
            ):
                check_known_prompt(manifest, job, delta, text, results["visual"])
            if text is None:
                row.update(status="analysis_required", copy_status="pending_text_analysis")
            else:
                row["transcription"] = text["texts"]
                try:
                    resolve_copy(text["texts"], delta["text_replacements"] or [])
                    row.update(
                        copy_status="passed",
                        status="ready" if results["visual"] is not None else "analysis_required",
                    )
                    if results["visual"] is not None:
                        try:
                            plan = resolve_design(
                                job, manifest["product_context"], text, results["visual"]
                            )
                            check_image_limits(
                                family,
                                job,
                                manifest["products"],
                                generation_prompt(plan, job["transform"], family),
                            )
                            row["design_sha256"] = digest(plan)
                        except ValueError as exc:
                            row.update(
                                status="blocked",
                                phase="design_preflight",
                                error_code="design_validation_failed",
                                error_type=type(exc).__name__,
                            )
                except CopyValidationError as exc:
                    row.update(status="blocked", copy_status="failed", **exc.diagnostic)
            if any(v["status"] in {"blocked", "invalid_cache"} for v in views.values()):
                row["status"] = "blocked"
                row.setdefault("recovery_action", "prepare_analysis_recovery")
        except ModelLimit as exc:
            jobs.append({**row, "status": "blocked", **exc.diagnostic})
            continue
        except UnverifiedHistory as exc:
            jobs.append({**row, "status": "blocked", **exc.diagnostic})
            continue
        except CopyValidationError as exc:
            row.update(status="blocked", copy_status="failed", **exc.diagnostic)
        except Exception as exc:
            row.update(
                status="blocked",
                phase="input_preflight",
                error_code="local_preflight_failed",
                error_type=type(exc).__name__,
            )
        if old_provider(manifest["options"]["image_model"]):
            row.update(
                status="blocked",
                recovery_action="prepare_unsubmitted_images_with_seedance_and_authorize",
            )
        if any(v["status"] == "outcome_unknown" for v in row.get("analysis", {}).values()):
            row.update(
                status="blocked",
                phase="analysis",
                error_code="analysis_outcome_unknown",
                recovery_action="verify_analysis_outcome",
            )
            for view in row["analysis"].values():
                if view["status"] == "outcome_unknown":
                    resolution = journal.get("analysis_resolution", view["attempt_id"])
                    if resolution:
                        row["status"] = "recovery_prepared"
                        row.update(
                            checked_target(
                                settings, journal, manifest, index, resolution["thread_id"]
                            )
                        )
                        if row.get("error_code"):
                            view.pop("recovery_thread_id", None)
                        break
        jobs.append(row)
    return {
        "thread_id": manifest["thread_id"],
        "jobs": jobs,
        "provider_requests": 0,
        "ready_for_generation": all(j["status"] in {"ready", "generated_preserved"} for j in jobs),
        "analysis_calls_may_be_billable": True,
    }


def prepare_recovery(service, parent: dict, updates: list, request_id: str) -> dict:
    with service.journal.connect() as db:
        version = db.execute("PRAGMA data_version").fetchone()
        return _prepare_recovery(service, parent, updates, request_id, db, version)


def _prepare_recovery(service, parent, updates, request_id, conn, version):
    if (
        not request_id
        or len(request_id) > 120
        or not updates
        or len({u.image_id for u in updates}) != len(updates)
    ):
        raise RecoveryRejected("Supply a stable request_id and unique selected recovery updates")
    if parent.get("alignment_policy") != REFERENCE_POLICY or parent["version"] != 2:
        raise RecoveryRejected("Analysis recovery requires a reference-first v2 run")
    updates = sorted(updates, key=lambda u: service.image_index(parent, u.image_id))
    journal = service.journal
    targets = {u.target_image_model for u in updates}
    if len(targets) != 1:
        raise RecoveryRejected("Choose one target_image_model for every selected image")
    target = targets.pop()
    legacy = old_provider(parent["options"]["image_model"])
    if bool(target) != legacy:
        raise RecoveryRejected("Supply target_image_model only for migration from T8")
    request_key = digest({"parent": parent["thread_id"], "request_id": request_id})
    extra = {"unknown_attempts", "accept_duplicate_charge", "verified_text", "verified_visual"}
    resolving = any(u.unknown_attempts for u in updates)
    fingerprint = digest(
        [u.model_dump(exclude_none=True, exclude=set() if resolving else extra) for u in updates]
    )
    previous = journal.get("analysis_recovery_request", request_key)
    if previous and previous.get("fingerprint"):
        if previous["fingerprint"] != fingerprint:
            raise RecoveryRejected("request_id already used with different updates")
        for update in updates:
            origin, pos = (
                migration_source(service, parent, update.image_id)
                if target
                else (parent, service.image_index(parent, update.image_id))
            )
            gate = checked_target(service.settings, journal, origin, pos)
            if gate.get("error_code"):
                raise RecoveryRejected(gate["error_code"] + ": inspect original recovery")
            if gate.get("recovery_thread_id") != previous["thread_id"]:
                raise RecoveryRejected("broken_recovery_link: inspect original recovery")
        return {
            "thread_id": previous["thread_id"],
            "status": "recovery_prepared",
            "idempotent": True,
            "auto_execute": False,
            "provider_requests": 0,
        }
    child = copy.deepcopy(parent)
    if target:
        child["options"]["image_model"] = target
        child["migration_sources"] = {}
    child.pop("thread_id")
    child["parent_thread_id"] = parent["thread_id"]
    child["analysis_recovery"] = {
        "parent_thread_id": parent["thread_id"],
        "request_id": request_id,
        "updates_sha256": digest(
            [u.model_dump(exclude=extra | {"target_image_model"}) for u in updates]
        )
        if not target and not resolving
        else fingerprint,
        "auto_execute": False,
    }
    child["jobs"] = []
    selected = []
    claims: dict[str, dict] = {}
    for update in updates:
        source, index = (
            migration_source(service, parent, update.image_id)
            if target
            else (parent, service.image_index(parent, update.image_id))
        )
        original = source["jobs"][index]
        key = job_key(source["thread_id"], index)
        if target:
            child["migration_sources"][update.image_id] = source["thread_id"]
        result = journal.get("job_result", key) or {}
        barrier = recovery_barrier(service.settings, journal, source, index)
        if barrier:
            if barrier.get("error_code") == "broken_recovery_link":
                raise RecoveryRejected("broken_recovery_link: inspect original recovery")
            if barrier["status"] == "recovery_prepared":
                if not previous:
                    raise RecoveryRejected(
                        "A recovery already exists for this image; follow its recovery_run_id"
                    )
            elif barrier.get("error_code") == "outside_analysis_recovery":
                raise RecoveryRejected(
                    "outside_analysis_recovery: failure outside analysis/copy; "
                    + barrier["recovery_action"]
                )
            else:
                raise RecoveryRejected(
                    barrier.get("error_code", "image_operation_exists")
                    + ": Recovery cannot touch generated or submitted images; resume/reconcile"
                )
        prepared = prepare_reference(service.settings.workspace, original, readonly=True)
        try:
            views = {
                k: inspect_analysis(service.settings, journal, prepared, k)[0]
                for k in ("text", "visual")
            }
        except UnverifiedHistory as exc:
            raise RecoveryRejected(str(exc)) from None
        if target:
            # Legacy successes may have been recorded with a non-default token cap.
            # Without a matching contract key, an identified previous result cannot
            # safely be treated as a never-attempted field.
            for stage, view in views.items():
                if view["status"] != "analysis_required" or view["attempts"]:
                    continue
                field = "texts" if stage == "text" else "scene"
                for _, historical in journal.records("llm"):
                    data = historical.get("result")
                    if isinstance(data, list) and any(
                        isinstance(item, dict)
                        and item.get("image_id") == update.image_id
                        and field in item
                        for item in data
                    ):
                        raise RecoveryRejected("Cannot verify historical analysis result contract")
            evidence = result.get("cache_key")
            kind = result.get("analysis_kind")
            if evidence and (
                kind not in views
                or evidence not in (views[kind].get("cache_key"), views[kind].get("continued_from"))
            ):
                raise RecoveryRejected("Cannot verify historical analysis cache key")
        pending = {k: v["attempt_id"] for k, v in views.items() if v["status"] == "outcome_unknown"}
        if pending != update.unknown_attempts:
            raise RecoveryRejected(
                "Verify current unknown analysis attempts before recovery or migration"
            )
        for kind, token in pending.items():
            if journal.get("analysis_resolution", token):
                raise RecoveryRejected("Attempt already resolved, follow existing recovery")
            members = views[kind].get("attempt_image_ids") or [update.image_id]
            claim = claims.setdefault(token, {"kind": kind, "members": members, "decisions": {}})
            if claim["kind"] != kind or claim["members"] != members:
                raise RecoveryRejected("Conflicting analysis attempt identity")
            claim["decisions"][update.image_id] = kind in update.retry_kinds
        if not target and not pending and result.get("generation_status") != "blocked":
            row = preflight(service.settings, journal, source, [update.image_id])["jobs"][0]
            if not update.retry_kinds or not all(
                row.get("analysis", {}).get(kind, {}).get("status") in {"blocked", "invalid_cache"}
                for kind in update.retry_kinds
            ):
                raise RecoveryRejected("Select a failed pre-image job with proven blocked analysis")
        job = copy.deepcopy(original)
        if target:
            job["canvas_model"] = target
        proofs = freeze_evidence(service.settings, journal, prepared, views)
        if proofs:
            job["analysis_evidence"] = proofs
        if update.delta is not None:
            job["delta"] = update.delta.model_dump()
        scopes = dict(job.get("analysis_retry_scopes", {}))
        offsets = dict(job.get("analysis_retry_offsets", {}))
        for kind in sorted(set(update.retry_kinds) | set(pending)):
            offsets.pop(kind, None)
            if kind in pending:
                job.setdefault("resolved_attempts", {}).setdefault(kind, []).append(pending[kind])
                if kind in update.retry_kinds:
                    if (
                        effective_delta(child["product_context"], job["delta"])[
                            "texts" if kind == "text" else "scene"
                        ]
                        is not None
                    ):
                        raise RecoveryRejected("Retry requires missing analysis field")
                    if views[kind]["attempts"] < 6:
                        offsets[kind] = views[kind]["attempts"]
                else:
                    verified = update.verified_text if kind == "text" else update.verified_visual
                    job.setdefault("verified_analysis", {})[kind] = {
                        "attempts": views[kind]["attempts"],
                        "attempt_id": pending[kind],
                        "result": [verified.model_dump()],
                    }
            scopes[kind] = digest(
                {
                    "parent": parent["thread_id"],
                    "image": update.image_id,
                    "request_id": request_id,
                    "kind": kind,
                }
            )
        if offsets:
            job["analysis_retry_offsets"] = offsets
        else:
            job.pop("analysis_retry_offsets", None)
        job["analysis_retry_scopes"] = scopes
        child["jobs"].append(job)
        selected.append((key, original))
    for claim in claims.values():
        if len(claim["members"]) > 1 and set(claim["decisions"]) != set(claim["members"]):
            raise RecoveryRejected("Verify all original batch members in one recovery request")
    child["options"]["selected_image_ids"] = [j["image_id"] for j in child["jobs"]]
    child["thread_id"] = digest(child)
    request_key = digest({"parent": parent["thread_id"], "request_id": request_id})
    previous_request = journal.get("analysis_recovery_request", request_key)
    if previous_request and previous_request["thread_id"] != child["thread_id"]:
        raise RecoveryRejected(
            "request_id already used with different updates; "
            "do not change an existing recovery request"
        )
    existing = journal.get("manifest", child["thread_id"])
    if existing is not None:
        if existing != child or any(
            edge_at(journal, k)[1] != child["thread_id"] for k, _ in selected
        ):
            raise RecoveryRejected("broken_recovery_link: inspect original recovery")
        return {
            "thread_id": child["thread_id"],
            "status": "recovery_prepared",
            "idempotent": True,
            "provider_requests": 0,
        }
    for (key, original), update in zip(selected, updates, strict=True):
        if edge_at(journal, key)[0]:
            raise RecoveryRejected(
                "A recovery already exists for this image; follow its recovery_run_id"
            )
        old_job = prepare_reference(service.settings.workspace, original, readonly=True)
        for kind in update.retry_kinds:
            view, _ = inspect_analysis(service.settings, journal, old_job, kind)
            if (
                view["status"] == "outcome_unknown"
                and update.unknown_attempts.get(kind) == view["attempt_id"]
            ):
                continue
            if view["status"] == "retry_available":
                raise RecoveryRejected(
                    "Analysis has remaining attempts; "
                    "resume original run without resetting its budget"
                )
            if view["status"] not in {"blocked", "invalid_cache"}:
                raise RecoveryRejected(
                    "Reset only a failed analysis kind; successful analysis must be reused"
                )
            if view.get("terminal_http") and not update.allow_terminal_http_retry:
                raise RecoveryRejected(
                    "Terminal HTTP failure requires confirmed configuration repair "
                    "before explicit retry"
                )
    report = preflight(service.settings, journal, child)
    if any(j["status"] in {"blocked", "recovery_prepared"} for j in report["jobs"]):
        return {
            "thread_id": parent["thread_id"],
            "status": "preflight_failed",
            "preflight": report,
            "provider_requests": 0,
        }
    sources = {original["image_id"]: key.rsplit(":", 1)[0] for key, original in selected}
    conn.execute("BEGIN IMMEDIATE")
    if conn.execute("PRAGMA data_version").fetchone() != version:
        raise RecoveryRejected("Recovery evidence changed; repeat offline preflight")
    with conn:
        conn.execute(
            "INSERT INTO records VALUES(?,?,?)", ("manifest", child["thread_id"], canonical(child))
        )
        conn.execute(
            "INSERT INTO records VALUES(?,?,?)",
            (
                "analysis_recovery_request",
                request_key,
                canonical(
                    {
                        "thread_id": child["thread_id"],
                        "fingerprint": fingerprint,
                        "sources": sources,
                    }
                ),
            ),
        )
        for token, claim in claims.items():
            conn.execute(
                "INSERT INTO records VALUES(?,?,?)",
                (
                    "analysis_resolution",
                    token,
                    canonical(
                        {
                            **claim,
                            "thread_id": child["thread_id"],
                            "sources": {iid: sources[iid] for iid in claim["decisions"]},
                        }
                    ),
                ),
            )
        for key, _ in selected:
            conn.execute(
                "INSERT INTO records VALUES(?,?,?)",
                (
                    "migration_link" if target else "analysis_recovery_link",
                    key,
                    canonical(
                        {
                            "recovery_thread_id": child["thread_id"],
                            "recovery_action": "follow_recovery_run",
                        }
                    ),
                ),
            )
    return {
        "thread_id": child["thread_id"],
        "status": "recovery_prepared",
        "preflight": report,
        "provider_requests": 0,
        "auto_execute": False,
    }
