import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import portalocker
import pytest
from PIL import Image
from test_workflow import FakeProvider

from image_replicator.analysis import analysis_key, prepare_reference
from image_replicator.config import Settings
from image_replicator.inputs import freeze
from image_replicator.models import (
    AnalysisRecoveryUpdate,
    GraphState,
    RunOptions,
    TextBatch,
    VisualBatch,
)
from image_replicator.provider import LLMHTTPFailure, ProviderFailure
from image_replicator.recovery import RecoveryRejected
from image_replicator.routing import WorkspaceRouter
from image_replicator.server import Service
from image_replicator.storage import canonical
from image_replicator.workflow_v2 import ImageWorkflow, result_key


@pytest.fixture
def setup_recovery(workspace, monkeypatch):
    async def no_delay(_):
        pass

    monkeypatch.setattr("image_replicator.workflow.asyncio.sleep", no_delay)
    settings = Settings(workspace, workspace, poll_seconds=0)
    service = Service(settings)
    provider = FakeProvider()
    return service, ImageWorkflow(settings, service.journal, provider), provider


async def test_seven_successes_and_four_failures_recover_without_repeating_successes(
    setup_recovery,
):
    service, workflow, provider = setup_recovery
    root = service.settings.workspace
    for number in range(11, 19):
        Image.new("RGB", (8, 8), "white").save(root / f"references/images_1/{number}.png")
    deltas = (
        [
            {
                "scene": "fixture",
                "text_replacements": [{"old": "absent label", "new": "brand", "source": "fixture"}],
            },
        ]
        * 2
        + [{"texts": []}] * 2
        + [{"texts": [], "scene": "fixture"}] * 7
    )
    (root / "prompts/images_1.json").write_text(canonical(deltas), encoding="utf-8")
    parent = freeze(root, RunOptions(concurrency=3))
    scene_ids = {j["image_id"] for j in parent["jobs"][2:4]}
    original_analyze = provider.analyze
    failing = True

    async def analyze(body):
        ids = [
            json.loads(p["text"])["image_id"]
            for p in body["messages"][1]["content"]
            if p["type"] == "text"
        ]
        if failing and any(i in scene_ids for i in ids):
            provider.analysis.append(body)
            raise ProviderFailure("fixture-private-upstream-payload")
        return await original_analyze(body)

    provider.analyze = analyze
    assert (await workflow.execute(parent))["status"] == "partial"
    thread = parent["thread_id"]
    assert len(provider.submissions) == 7
    before_calls = len(provider.analysis)
    before_manifest = canonical(service.manifest(thread))
    before_results = {
        i: service.journal.get("job_result", result_key(thread, i)) for i in range(11)
    }
    before_images = dict(service.journal.records("image"))
    hashes = {
        r["artifact"]: hashlib.sha256((root / r["artifact"]).read_bytes()).hexdigest()
        for r in before_results.values()
        if r.get("artifact")
    }
    before_llm = copy.deepcopy(dict(service.journal.records("llm")))
    report = service.preflight(thread)
    assert len(provider.analysis) == before_calls
    assert [r["status"] for r in report["jobs"]] == ["blocked"] * 4 + ["generated_preserved"] * 7
    assert report["jobs"][0]["replacement_indexes"] == [0]
    assert report["jobs"][0]["error_code"] == "copy_replacement_unmatched"
    assert before_results[0]["phase"] == "copy_preflight"
    assert before_results[2]["phase"] == "analysis"

    updates = [
        AnalysisRecoveryUpdate(
            image_id=j["image_id"], delta={"text_replacements": [], "scene": "fixture"}
        )
        for j in parent["jobs"][:2]
    ]
    updates += [
        AnalysisRecoveryUpdate(image_id=j["image_id"], retry_kinds=["visual"])
        for j in parent["jobs"][2:4]
    ]
    recovery = service.recover_analysis(thread, updates, "offline-recovery-1")
    child = service.manifest(recovery["thread_id"])
    assert len(child["jobs"]) == 4
    assert recovery["provider_requests"] == 0 and not recovery["auto_execute"]
    assert service.recover_analysis(thread, updates, "offline-recovery-1")["idempotent"]
    with pytest.raises(RecoveryRejected, match="already exists"):
        service.recover_analysis(thread, updates, "accidental-duplicate")
    assert canonical(service.manifest(thread)) == before_manifest
    assert dict(service.journal.records("llm")) == before_llm
    assert dict(service.journal.records("image")) == before_images
    assert len(provider.submissions) == 7
    # Re-executing the parent follows recovery links instead of retrying its four jobs.
    await workflow.execute(parent)
    assert len(provider.analysis) == before_calls and len(provider.submissions) == 7
    failing = False
    restarted = Service(service.settings)
    router = WorkspaceRouter(service.settings, task_workspaces=True)
    child_id = router.bind(restarted, child["thread_id"])
    assert (
        router.expose(restarted, restarted.status(thread))["jobs"][0]["recovery_run_id"] == child_id
    )
    result = await ImageWorkflow(service.settings, restarted.journal, provider).execute(child)
    assert result["generation_complete"]
    assert len(provider.submissions) == 11 and len(provider.analysis) == before_calls + 2
    assert dict(service.journal.records("llm")).items() >= before_llm.items()
    assert all(
        service.journal.get("job_result", result_key(thread, i)) == saved
        for i, saved in before_results.items()
    )
    assert all(
        hashlib.sha256((root / name).read_bytes()).hexdigest() == value
        for name, value in hashes.items()
    )
    assert all(service.journal.get("image", key) == value for key, value in before_images.items())


async def test_success_clears_active_and_legacy_error_markers(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    state = GraphState(manifest["thread_id"], manifest)
    state.prepared = [prepare_reference(workflow.root, manifest["jobs"][0])]
    provider.fail_primary = True
    await workflow.describe(state, "text")
    key, record = service.journal.records("llm")[0]
    assert "error" not in record and record["failure_history"]
    record["error"] = "LLM request or strict output validation failed"
    service.journal.put("llm", key, record)
    calls = len(provider.analysis)
    await workflow.describe(state, "text")
    assert len(provider.analysis) == calls
    assert "error" not in service.journal.get("llm", key)


async def test_schema_errors_are_located_without_echoing_input(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(
        workflow.root,
        RunOptions(selected_image_ids=[freeze(workflow.root, RunOptions())["jobs"][0]["image_id"]]),
    )
    secret = "fixture-secret-not-for-diagnostics"

    async def bad_scene(body):
        iid = manifest["jobs"][0]["image_id"]
        provider.analysis.append(body)
        if body["response_format"]["json_schema"]["name"] == "text_batch":
            return json.dumps({"images": [{"image_id": iid, "texts": []}]})
        return json.dumps({"images": [{"image_id": iid, "scene": [secret], secret: secret}]})

    provider.analyze = bad_scene
    await workflow.execute(manifest)
    row = service.status(manifest["thread_id"])["jobs"][0]
    assert row["phase"] == "analysis" and row["error_code"] == "analysis_schema_validation_failed"
    assert {e["type"] for e in row["schema_errors"]} == {"string_type", "extra_forbidden"}
    assert secret not in canonical(row)
    report = service.preflight(manifest["thread_id"])
    assert secret not in canonical(report)
    assert report["jobs"][0]["analysis"]["visual"]["status"] == "blocked"


@pytest.mark.parametrize(
    "image_status", ["unknown", "submitting", "pending", "success", "downloaded", "failed"]
)
def test_recovery_never_touches_an_existing_image_receipt(setup_recovery, image_status):
    service, workflow, _ = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    service.journal.put("run_job", result_key(thread, 0), {"key": "receipt"})
    service.journal.put("image", "receipt", {"status": image_status, "attempts": 1})
    with pytest.raises(RecoveryRejected, match="submitted images"):
        service.recover_analysis(
            thread,
            [AnalysisRecoveryUpdate(image_id=manifest["jobs"][0]["image_id"], delta={})],
            "unsafe",
        )
    assert len(service.journal.records("manifest")) == 1


def test_terminal_retry_needs_confirmation_and_request_identity_is_stable(setup_recovery):
    service, workflow, _ = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    key = analysis_key(service.settings, "visual", [job], VisualBatch.model_json_schema())
    service.journal.put(
        "llm", key, {"attempts": 1, "error": "LLM HTTP 400", "terminal_http_status": 400}
    )
    assert (
        service.preflight(thread)["jobs"][0]["analysis"]["visual"]["error_code"]
        == "analysis_http_failure"
    )
    # Supply validated text locally; visual analysis remains a failed explicit retry.
    update = AnalysisRecoveryUpdate(
        image_id=job["image_id"], delta={"texts": []}, retry_kinds=["visual"]
    )
    with pytest.raises(RecoveryRejected, match="confirmed configuration"):
        service.recover_analysis(thread, [update], "terminal-fix")
    update.allow_terminal_http_retry = True
    child = service.recover_analysis(thread, [update], "terminal-fix")
    assert child["status"] == "recovery_prepared"
    altered = update.model_copy(update={"delta": None})
    with pytest.raises(RecoveryRejected, match="different updates"):
        service.recover_analysis(thread, [altered], "terminal-fix")
    with portalocker.Lock(str(workflow.root / ".replicator/execution.lock"), timeout=0):
        with pytest.raises(portalocker.LockException):
            service.preflight(thread)


def test_unknown_text_is_not_claimed_as_a_passed_preflight(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    service.journal.put("manifest", manifest["thread_id"], manifest)
    report = service.preflight(manifest["thread_id"])
    assert not report["ready_for_generation"]
    assert all(j["copy_status"] == "pending_text_analysis" for j in report["jobs"])
    assert not provider.analysis and not provider.submissions


async def test_global_replacements_can_be_overridden_per_image_without_changing_theme(
    setup_recovery,
):
    service, workflow, provider = setup_recovery
    context = {
        "defaults": {
            "text_replacements": [{"old": "missing", "new": "brand", "source": "fixture"}],
            "design": {"brand_style": {"palette": ["#FF8800"], "text_color": "#FF8800"}},
        }
    }
    (workflow.root / "brief/design.json").write_text(canonical(context), encoding="utf-8")
    manifest = freeze(workflow.root, RunOptions())
    await workflow.execute(manifest)
    thread = manifest["thread_id"]
    report = service.preflight(thread)
    assert all(
        r["replacement_rule_source"] == "product_context.defaults.text_replacements"
        for r in report["jobs"]
    )
    row = report["jobs"][0]
    corrected = {**row["delta"], "text_replacements": []}
    prepared = service.recover_analysis(
        thread, [AnalysisRecoveryUpdate(image_id=row["image_id"], delta=corrected)], "copy-fix"
    )
    child = service.manifest(prepared["thread_id"])
    assert child["product_context"] == manifest["product_context"]
    assert (await workflow.execute(child))["generation_complete"]
    plan = service.design(child["thread_id"], row["image_id"])["plan"]
    assert plan["brand_style"]["palette"] == ["#FF8800"]
    assert len(provider.submissions) == 1
    assert all(service.status(thread)["jobs"][i]["generation_status"] == "blocked" for i in (1, 2))


async def test_non_analysis_node_failure_is_diagnosed_and_not_reset_as_analysis(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    for job in manifest["jobs"]:
        # A corrupt frozen image must be diagnosed as preprocessing, not LLM schema.
        job["sha256"] = "0" * 64
    await workflow.execute(manifest)
    row = service.status(manifest["thread_id"])["jobs"][0]
    assert row["phase"] == "preprocess" and row["error_code"] == "preprocess_failed"
    with pytest.raises(RecoveryRejected, match="outside analysis"):
        service.recover_analysis(
            manifest["thread_id"],
            [AnalysisRecoveryUpdate(image_id=row["image_id"], delta={})],
            "bad-preprocess-reset",
        )
    assert not provider.analysis and not provider.submissions


async def test_uncorrected_copy_does_not_prepare_a_child_or_spend_on_visual_analysis(
    setup_recovery,
):
    service, workflow, provider = setup_recovery
    replacement = [{"old": "missing", "new": "brand", "source": "fixture"}]
    (workflow.root / "prompts/images_1.json").write_text(
        canonical([{"text_replacements": replacement}] * 3), encoding="utf-8"
    )
    manifest = freeze(workflow.root, RunOptions())
    await workflow.execute(manifest)
    assert len(provider.analysis) == 3
    assert all(
        b["response_format"]["json_schema"]["name"] == "text_batch" for b in provider.analysis
    )
    update = AnalysisRecoveryUpdate(
        image_id=manifest["jobs"][0]["image_id"], delta={"text_replacements": replacement}
    )
    result = service.recover_analysis(manifest["thread_id"], [update], "still-wrong")
    assert result["status"] == "preflight_failed"
    assert len(service.journal.records("manifest")) == 1
    assert not service.journal.records("analysis_recovery_link")
    with pytest.raises(RecoveryRejected, match="Select unique"):
        service.preflight(manifest["thread_id"], [update.image_id, update.image_id])
    assert not provider.submissions


def test_valid_scene_with_stale_error_is_reused_not_reset(setup_recovery):
    service, workflow, provider = setup_recovery
    (workflow.root / "prompts/images_1.json").write_text(
        canonical([{"texts": []}] * 3), encoding="utf-8"
    )
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    key = analysis_key(service.settings, "visual", [job], VisualBatch.model_json_schema())
    service.journal.put(
        "llm",
        key,
        {
            "attempts": 6,
            "error": "LLM request or strict output validation failed",
            "result": [{"image_id": job["image_id"], "scene": "fixture"}],
        },
    )
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    row = service.preflight(thread, [job["image_id"]])["jobs"][0]
    assert row["status"] == "ready"
    assert row["analysis"]["visual"]["status"] == "succeeded"
    assert row["analysis"]["visual"]["stale_error_marker"]
    with pytest.raises(RecoveryRejected, match="successful analysis"):
        service.recover_analysis(
            thread,
            [AnalysisRecoveryUpdate(image_id=job["image_id"], retry_kinds=["visual"])],
            "unnecessary-reset",
        )
    assert not provider.analysis and not provider.submissions


def test_concurrent_preparation_is_one_recovery_with_no_duplicate_branch(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    update = AnalysisRecoveryUpdate(
        image_id=manifest["jobs"][0]["image_id"], delta={"texts": [], "scene": "fixture"}
    )

    def prepare(_):
        try:
            return service.recover_analysis(thread, [update], "concurrent-idempotent")["thread_id"]
        except portalocker.LockException:
            return None  # A caller may retry this same request after the active lock clears.

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(prepare, range(2)))
    ids = {value for value in outcomes if value}
    assert len(ids) == 1
    assert service.recover_analysis(thread, [update], "concurrent-idempotent")["thread_id"] in ids
    assert len(service.journal.records("manifest")) == 2
    assert len(service.journal.records("analysis_recovery_link")) == 1
    assert not provider.analysis and not provider.submissions


def test_non_exhausted_analysis_preserves_remaining_attempts(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    key = analysis_key(service.settings, "visual", [job], VisualBatch.model_json_schema())
    service.journal.put(
        "llm",
        key,
        {
            "attempts": 1,
            "error": "LLM request or strict output validation failed",
            "failure_history": [{"attempt": 1, "code": "analysis_schema_validation_failed"}],
        },
    )
    view = service.preflight(thread)["jobs"][0]["analysis"]["visual"]
    assert view["status"] == "retry_available"
    assert view["error_code"] == "analysis_previous_attempt_failed"
    assert view["recovery_action"] == "resume_original_run"
    with pytest.raises(RecoveryRejected, match="remaining attempts"):
        service.recover_analysis(
            thread,
            [AnalysisRecoveryUpdate(image_id=job["image_id"], retry_kinds=["visual"])],
            "not-exhausted",
        )
    assert service.journal.get("llm", key)["attempts"] == 1
    assert not provider.analysis and not provider.submissions


@pytest.mark.parametrize("status", [404, 429, 503])
async def test_http_evidence_and_recovery(setup_recovery, status):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]

    async def fail(body):
        provider.analysis.append(body)
        raise LLMHTTPFailure(status, "safe-id")

    provider.analyze = fail
    await workflow.execute(manifest)
    job = service.status(thread)["jobs"][0]
    view = service.preflight(thread)["jobs"][0]["analysis"]["text"]
    terminal = status == 404
    for row in (view, job):
        assert row["http_status"] == status
        assert row["terminal_http"] is terminal
        assert row["diagnostic_id"] == "safe-id"
        assert row["model"] == ("zhenzhen/gm-4-hydrogen" if terminal else "zhenzhen/gm-helium")
        assert row["attempts"] == (1 if terminal else 6)
    assert not provider.submissions
    update = AnalysisRecoveryUpdate(image_id=job["image_id"], retry_kinds=["text"])
    if terminal:
        with pytest.raises(RecoveryRejected, match="confirmed configuration"):
            service.recover_analysis(thread, [update], "new")
    else:
        assert service.recover_analysis(thread, [update], "new")["provider_requests"] == 0


@pytest.mark.parametrize("bad_json", [True, False])
async def test_last_failure_clears_stale_http(setup_recovery, bad_json):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions(concurrency=1))

    async def fail(body):
        provider.analysis.append(body)
        if len(provider.analysis) % 6:
            raise LLMHTTPFailure(503, "obsolete")
        if bad_json:
            return "private raw"
        raise httpx.ConnectError("private raw")

    provider.analyze = fail
    await workflow.execute(manifest)
    thread = manifest["thread_id"]
    for row in (
        service.status(thread)["jobs"][0],
        service.preflight(thread)["jobs"][0]["analysis"]["text"],
    ):
        assert row["http_status"] is row["diagnostic_id"] is None
        assert row["error_code"] == (
            "analysis_json_validation_failed" if bad_json else "analysis_provider_request_failed"
        )
        assert "private raw" not in canonical(row)


async def test_legacy_analysis_readthrough(setup_recovery):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    thread = manifest["thread_id"]
    service.journal.put("manifest", thread, manifest)
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    iid = job["image_id"]
    service.journal.put("job_result", result_key(thread, 0), {"generation_status": "blocked"})
    for kind, contract, record in [
        ("text", TextBatch, {"attempts": 1, "result": [{"image_id": iid, "texts": []}]}),
        (
            "visual",
            VisualBatch,
            {
                "attempts": 6,
                "failure_code": "analysis_http_failure",
                "failure_history": [{"attempt": 6, "http_status": 503}],
            },
        ),
    ]:
        key = analysis_key(
            service.settings, kind, [job], contract.model_json_schema(), "gemini-3.8-flash"
        )
        service.journal.put("llm", key, record)
    before = dict(service.journal.records("llm"))
    views = service.preflight(thread)["jobs"][0]["analysis"]
    assert views["text"]["status"] == "succeeded"
    assert views["visual"]["http_status"] == 503 and views["visual"]["model"] is None
    child = service.recover_analysis(
        thread, [AnalysisRecoveryUpdate(image_id=iid, retry_kinds=["visual"])], "retry"
    )
    assert not provider.analysis and not provider.submissions
    await workflow.execute(service.manifest(child["thread_id"]))
    assert len(provider.analysis) == len(provider.submissions) == 1
    assert provider.analysis[0]["response_format"]["json_schema"]["name"] == "visual_batch"
    assert service.preflight(thread)["jobs"][0]["status"] == "recovery_prepared"
    assert service.manifest(thread) == manifest
    for k, v in before.items():
        assert service.journal.get("llm", k) == v


@pytest.mark.parametrize("invalid", [True, False])
async def test_legacy_attempts_survive_restart(setup_recovery, invalid):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    key = analysis_key(
        service.settings, "text", [job], TextBatch.model_json_schema(), "gemini-3.8-flash"
    )
    old = {
        "attempts": 3,
        "error": "failed",
        "failure_history": [{"attempt": 3, "http_status": 503}],
    }
    if invalid:
        old["result"] = []
    service.journal.put("llm", key, old)
    state = GraphState(manifest["thread_id"], manifest, [job])
    restarted = ImageWorkflow(service.settings, service.journal, provider)
    if invalid:
        with pytest.raises(ProviderFailure, match="invalid_analysis_cache"):
            await restarted.describe_text(state)
        assert not provider.analysis
    else:
        await restarted.describe_text(state)
        assert [b["model"] for b in provider.analysis] == ["zhenzhen/gm-helium"]
        new = analysis_key(service.settings, "text", [job], TextBatch.model_json_schema())
        saved = service.journal.get("llm", new)
        assert saved["attempts"] == 4 and "error" not in saved
    assert service.journal.get("llm", key) == old


async def test_ten_text_outages_one_recovery(setup_recovery):
    service, workflow, provider = setup_recovery
    for n in range(11, 18):
        Image.new("RGB", (16, 16), "blue").save(workflow.root / f"references/images_1/{n}.png")
    parent = freeze(workflow.root, RunOptions(concurrency=3))
    thread = parent["thread_id"]
    original = provider.analyze

    async def outage(body):
        provider.analysis.append(body)
        raise LLMHTTPFailure(503, "example")

    provider.analyze = outage
    await workflow.execute(parent)
    jobs = service.status(thread)["jobs"]
    assert len(jobs) == 10 and all(
        j["analysis_kind"] == "text" and j["attempts"] == 6 for j in jobs
    )
    assert len(provider.analysis) == 60 and not provider.submissions
    assert all(
        b["response_format"]["json_schema"]["name"] == "text_batch" for b in provider.analysis
    )
    assert sum(b["model"] == "zhenzhen/gm-helium" for b in provider.analysis) == 30
    update = AnalysisRecoveryUpdate(image_id=jobs[0]["image_id"], retry_kinds=["text"])
    child = service.recover_analysis(thread, [update], "recover-one")
    provider.analyze = original
    await workflow.execute(service.manifest(child["thread_id"]))
    assert len(provider.analysis) == 62 and len(provider.submissions) == 1
    assert service.status(thread)["jobs"][1:] == jobs[1:]


@pytest.mark.parametrize("old_model", ["gpt-image-2.5-sunburst", "gpt-image-2.6-flare"])
async def test_legacy_v2_receipts_without_checkpoints(setup_recovery, old_model):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions())
    manifest["options"]["image_model"] = old_model
    thread = manifest["thread_id"]
    for i, status in enumerate(["pending", "unknown"]):
        key = str(i) * 64
        service.journal.put("run_job", result_key(thread, i), {"key": key})
        service.journal.put("image", key, {"status": status, "attempts": 1, "task_id": "old"})
    queries = []

    async def query(task):
        queries.append(task)
        return {"status": "SUCCESS", "data": {"data": [{}]}}

    async def download(item, path):
        path.parent.mkdir(exist_ok=True, parents=True)
        Image.new("RGB", (1024, 1024), "blue").save(path, format="PNG")

    provider.query = query
    provider.download = download
    for _ in range(2):
        await workflow.execute(manifest)
        jobs = service.status(thread)["jobs"]
        assert jobs[0]["status"] == "pending"
        assert jobs[1]["status"] == "unknown"
        assert (
            jobs[2]["recovery_action"] == "prepare_unsubmitted_images_with_seedance_and_authorize"
        )
    assert not queries and not provider.analysis and not provider.submissions
    assert service.manifest(thread) == manifest


def old_lineage(service):
    from image_replicator.storage import digest

    parent = freeze(service.settings.workspace, RunOptions())
    parent["options"]["image_model"] = "gpt-image-2.5-flare"
    parent.pop("thread_id")
    thread = parent["thread_id"] = digest(parent)
    service.journal.put("manifest", thread, parent)
    child = copy.deepcopy(parent)
    child.pop("thread_id")
    child["parent_thread_id"] = thread
    child["jobs"] = child["jobs"][:1]
    child["jobs"][0]["analysis_retry_scopes"] = {"text": "successful-retry"}
    cid = child["thread_id"] = digest(child)
    service.journal.put("manifest", cid, child)
    service.journal.put("analysis_recovery_link", thread + ":0", {"recovery_thread_id": cid})
    return parent, child


def seed_analysis(service, manifest, kind, record, model="gemini-3.8-flash"):
    job = prepare_reference(service.settings.workspace, manifest["jobs"][0])
    schema = (VisualBatch if kind == "visual" else TextBatch).model_json_schema()
    key = analysis_key(service.settings, kind, [job], schema, model)
    service.journal.put("llm", key, record)
    return key


@pytest.mark.parametrize("exhausted", [True, False])
@pytest.mark.parametrize("entry", ["root", "child"])
async def test_migrate_scoped_chain(setup_recovery, exhausted, entry):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    t = parent["thread_id"]
    iid = child["jobs"][0]["image_id"]
    failed = {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]}
    if exhausted:
        seed_analysis(s, parent, "text", failed)
    seed_analysis(s, child, "text", {"attempts": 2, "result": [{"image_id": iid, "texts": []}]})
    seed_analysis(s, child, "visual", failed)
    before = dict(s.journal.records("llm"))
    if entry == "child":
        t = child["thread_id"]
    s = Service(Settings(w.root, w.root, max_output_tokens=4096, poll_seconds=0))
    w = ImageWorkflow(s.settings, s.journal, p)
    no_retry = AnalysisRecoveryUpdate(
        image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare"
    )
    assert s.recover_analysis(t, [no_retry], "unselected")["status"] == "preflight_failed"
    assert not s.journal.records("migration_link")
    update = AnalysisRecoveryUpdate(
        image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare", retry_kinds=["visual"]
    )
    out = s.recover_analysis(t, [update], "move")
    migrated = s.manifest(out["thread_id"])
    assert migrated["migration_sources"][iid] == child["thread_id"]
    assert s.preflight(out["thread_id"])["jobs"][0]["analysis"]["text"]["status"] == "succeeded"
    assert Service(s.settings).recover_analysis(t, [update], "move")["idempotent"]
    with pytest.raises(RecoveryRejected, match="different updates"):
        s.recover_analysis(
            t,
            [update.model_copy(update={"target_image_model": "zhenzhen-image-g-v2.6-sunburst"})],
            "move",
        )
    assert not p.analysis and not p.submissions
    from unittest.mock import AsyncMock

    p.query = AsyncMock(wraps=p.query)
    p.download = AsyncMock(wraps=p.download)
    await w.execute(migrated)
    assert p.query.await_count == p.download.await_count == 1
    assert [b["response_format"]["json_schema"]["name"] for b in p.analysis] == ["visual_batch"]
    assert len(p.submissions) == 1
    assert s.manifest(parent["thread_id"]) == parent and s.manifest(child["thread_id"]) == child
    assert all(s.journal.get("llm", k) == v for k, v in before.items())


@pytest.mark.parametrize("problem", ["cycle", "broken", "workspace", "identity"])
def test_migration_conflicts(setup_recovery, problem):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    t = parent["thread_id"]
    cid = child["thread_id"]
    if problem in {"broken", "cycle"}:
        s.journal.put(
            "analysis_recovery_link",
            cid + ":0",
            {"recovery_thread_id": t if problem == "cycle" else "0" * 64},
        )
    else:
        for m in [child, parent] if problem == "workspace" else [child]:
            if problem == "workspace":
                m["jobs"][0]["path"] = str(w.root.parent / "outside.png")
            else:
                m["jobs"][0]["sha256"] = "0" * 64
            s.journal.put("manifest", m["thread_id"], m)
    update = AnalysisRecoveryUpdate(
        image_id=child["jobs"][0]["image_id"], target_image_model="zhenzhen-image-g-v2.6-flare"
    )
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(t, [update], "move")
    assert not s.journal.records("migration_link") and not p.analysis and not p.submissions


async def test_migrate_remaining_attempts(setup_recovery):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    seed_analysis(
        s,
        child,
        "text",
        {"attempts": 3, "failure_history": [{"attempt": 3, "http_status": 503}], "error": "503"},
    )
    update = AnalysisRecoveryUpdate(
        image_id=child["jobs"][0]["image_id"], target_image_model="zhenzhen-image-g-v2.6-sunburst"
    )
    out = s.recover_analysis(child["thread_id"], [update], "remaining")
    await w.execute(s.manifest(out["thread_id"]))
    assert p.analysis[0]["model"] == "zhenzhen/gm-helium"


@pytest.mark.parametrize("changed", [False, True])
def test_preflight_before_first_execution(setup_recovery, changed):
    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    iid = m["jobs"][0]["image_id"]
    update = AnalysisRecoveryUpdate(image_id=iid, retry_kinds=["text"])
    key = seed_analysis(
        s, m, "text", {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 429}]}
    )
    assert s.preflight(t)["jobs"][0]["recovery_action"] == "prepare_analysis_recovery"
    if changed:
        s.journal.put("llm", key, {"attempts": 1, "result": [{"image_id": iid, "texts": []}]})
        with pytest.raises(RecoveryRejected):
            s.recover_analysis(t, [update], "recover")
    else:
        assert not s.recover_analysis(t, [update], "recover")["auto_execute"]
        assert s.recover_analysis(t, [update], "recover")["idempotent"]
    assert not s.journal.records("job_result") and not p.analysis and not p.submissions


@pytest.mark.parametrize("kind", ["text", "visual"])
@pytest.mark.parametrize("verified", [True, False])
async def test_unknown_resolution(setup_recovery, kind, verified):
    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    iid = m["jobs"][0]["image_id"]
    s.journal.put("manifest", t, m)
    key = seed_analysis(
        s,
        m,
        kind,
        {
            "attempts": 3,
            "model": "legacy",
            "error": "private raw",
            "failure_history": [{"attempt": 2, "http_status": 503}],
        },
    )
    other = "text" if kind == "visual" else "visual"
    seed_analysis(
        s,
        m,
        other,
        {
            "attempts": 1,
            "result": [
                {"image_id": iid, **({"texts": []} if other == "text" else {"scene": "fixture"})}
            ],
        },
    )
    row = s.preflight(t, [iid])["jobs"][0]
    view = row["analysis"][kind]
    token = view["attempt_id"]
    assert row["recovery_action"] == "verify_analysis_outcome" and view["http_status"] is None
    assert Service(s.settings).status(t)["jobs"][0]["attempt_id"] == token
    assert "private raw" not in canonical(row)
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(
            t,
            [
                AnalysisRecoveryUpdate(
                    image_id=iid, retry_kinds=[kind], allow_terminal_http_retry=True
                )
            ],
            "unsafe",
        )
    with pytest.raises(ValueError):
        AnalysisRecoveryUpdate(image_id=iid, retry_kinds=[kind], unknown_attempts={kind: token})
    params = (
        {
            "verified_" + kind: {
                "image_id": iid,
                **({"texts": []} if kind == "text" else {"scene": "fixture"}),
            }
        }
        if verified
        else {"accept_duplicate_charge": True, "retry_kinds": [kind]}
    )
    u = AnalysisRecoveryUpdate(image_id=iid, unknown_attempts={kind: token}, **params)
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(t, [u.model_copy(update={"unknown_attempts": {kind: "wrong"}})], "wrong")

    def confirm(_):
        try:
            return Service(s.settings).recover_analysis(t, [u], "confirm")["thread_id"]
        except portalocker.LockException:
            return None

    with ThreadPoolExecutor(2) as pool:
        created = set(pool.map(confirm, range(2))) - {None}
    assert len(created) == 1
    child = created.pop()
    assert s.recover_analysis(t, [u], "confirm")["thread_id"] == child
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(t, [u], "repeat")
    assert not p.analysis and not p.submissions
    await w.execute(s.manifest(child))
    assert [b["model"] for b in p.analysis] == ([] if verified else ["zhenzhen/gm-helium"])
    assert len(p.submissions) == 1 and s.journal.get("llm", key)["attempts"] == 3


def test_unknown_migration_and_stale_confirmation(setup_recovery):
    s, w, p = setup_recovery
    parent, m = old_lineage(s)
    iid = m["jobs"][0]["image_id"]
    key = seed_analysis(s, m, "visual", {"attempts": 6})
    token = s.preflight(m["thread_id"], [iid])["jobs"][0]["analysis"]["visual"]["attempt_id"]
    u = AnalysisRecoveryUpdate(
        image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare", retry_kinds=["visual"]
    )
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(parent["thread_id"], [u], "move")
    s.journal.put("llm", key, {"attempts": 6, "result": [{"image_id": iid, "scene": "success"}]})
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(
            parent["thread_id"],
            [
                u.model_copy(
                    update={"unknown_attempts": {"visual": token}, "accept_duplicate_charge": True}
                )
            ],
            "stale",
        )
    assert not p.analysis and not p.submissions


@pytest.mark.parametrize("kind", ["text", "visual"])
async def test_graph_restart_unknown_stops_before_following_nodes(setup_recovery, kind):
    s, w, p = setup_recovery
    iid = freeze(w.root, RunOptions())["jobs"][0]["image_id"]
    m = freeze(w.root, RunOptions(selected_image_ids=[iid], review_mode="vision"))
    t = m["thread_id"]
    original = p.analyze

    async def interrupt(body):
        if body["response_format"]["json_schema"]["name"] == kind + "_batch":
            p.analysis.append(body)
            raise httpx.ReadTimeout("never expose this")
        return await original(body)

    p.analyze = interrupt
    await w.execute(m)
    expected = 1 if kind == "text" else 2
    assert len(p.analysis) == expected and not p.submissions
    token = s.preflight(t)["jobs"][0]["analysis"][kind]["attempt_id"]
    stamps = {f: f.stat().st_mtime_ns for f in (w.root / ".replicator/prepared-v2").glob("*.png")}
    assert stamps and Service(s.settings).status(t)["jobs"][0]["attempt_id"] == token
    assert all(f.stat().st_mtime_ns == stamp for f, stamp in stamps.items())
    await ImageWorkflow(w.settings, Service(w.settings).journal, p).execute(m)
    changed = Service(Settings(w.root, w.root, max_output_tokens=4000))
    assert changed.preflight(t)["jobs"][0]["analysis"][kind]["attempt_id"] == token
    await ImageWorkflow(changed.settings, changed.journal, p).execute(m)
    assert s.status(t)["jobs"][0]["recovery_action"] == "verify_analysis_outcome"
    assert len(p.analysis) == expected and not p.submissions


async def test_unknown_sixth_attempt_needs_explicit_reset(setup_recovery):
    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    iid = m["jobs"][0]["image_id"]
    seed_analysis(s, m, "text", {"attempts": 6, "model": "old"})
    seed_analysis(s, m, "visual", {"attempts": 1, "result": [{"image_id": iid, "scene": "scene"}]})
    token = s.preflight(t)["jobs"][0]["analysis"]["text"]["attempt_id"]
    update = AnalysisRecoveryUpdate(
        image_id=iid,
        retry_kinds=["text"],
        unknown_attempts={"text": token},
        accept_duplicate_charge=True,
    )
    child = s.recover_analysis(t, [update], "explicit")
    assert not p.analysis and not p.submissions
    await w.execute(s.manifest(child["thread_id"]))
    assert [b["model"] for b in p.analysis] == ["zhenzhen/gm-4-hydrogen"]
    assert len(p.submissions) == 1


async def test_verified_transcription_preserves_replacements(setup_recovery):
    s, w, p = setup_recovery
    rule = {"old": "apple", "new": "orange", "source": "fixture"}
    (w.root / "prompts/images_1.json").write_text(
        canonical([{"scene": "fixture", "text_replacements": [rule]}] * 3), encoding="utf8"
    )
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    iid = m["jobs"][0]["image_id"]
    seed_analysis(s, m, "text", {"attempts": 1})
    token = s.preflight(t)["jobs"][0]["analysis"]["text"]["attempt_id"]
    block = {
        "content": "apple",
        "box": {"x": 1, "y": 2, "width": 120, "height": 40},
        "css": "color: red",
    }
    update = AnalysisRecoveryUpdate(
        image_id=iid,
        unknown_attempts={"text": token},
        verified_text={"image_id": iid, "texts": [block]},
    )
    out = s.recover_analysis(t, [update], "reuse")
    assert out["status"] == "recovery_prepared"
    assert out["preflight"]["jobs"][0]["analysis"]["text"]["status"] == "succeeded"
    child = s.manifest(out["thread_id"])
    assert child["jobs"][0]["delta"] == m["jobs"][0]["delta"]
    await w.execute(child)
    assert not p.analysis and len(p.submissions) == 1
    assert json.loads(p.submissions[0]["prompt"])["replication"]["texts"][0]["content"] == "orange"


@pytest.mark.parametrize("fault", ["absent", "wrong", "orphan", "key"])
def test_direct_child_requires_proven_origin(setup_recovery, fault):
    from image_replicator.storage import digest

    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    t = parent["thread_id"]
    if fault == "orphan":
        child["parent_thread_id"] = "f" * 64
        child.pop("thread_id")
        child["thread_id"] = digest(child)
        s.journal.put("manifest", child["thread_id"], child)
    elif fault == "key":
        s.journal.put(
            "job_result",
            child["thread_id"] + ":0",
            {"analysis_kind": "text", "cache_key": "lost", "phase": "analysis"},
        )
    elif fault == "absent":
        with s.journal.connect() as db:
            db.execute("DELETE FROM records WHERE kind='analysis_recovery_link'")
    else:
        s.journal.put("analysis_recovery_link", t + ":0", {"recovery_thread_id": "f" * 64})
    u = AnalysisRecoveryUpdate(
        image_id=child["jobs"][0]["image_id"], target_image_model="zhenzhen-image-g-v2.6-flare"
    )
    before = dict(s.journal.records("manifest"))
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(child["thread_id"], [u], "broken")
    assert dict(s.journal.records("manifest")) == before
    assert not s.journal.records("analysis_recovery_request") and not s.journal.records(
        "migration_link"
    )
    assert not p.analysis and not p.submissions


@pytest.mark.parametrize("dangling", [True, False])
def test_exhausted_barrier_rechecked(setup_recovery, dangling):
    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    iid = m["jobs"][0]["image_id"]
    seed_analysis(
        s, m, "text", {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]}
    )
    assert s.preflight(t, [iid])["jobs"][0]["recovery_action"] == "prepare_analysis_recovery"
    if dangling:
        s.journal.put("run_job", t + ":0", {"key": "lost"})
    else:
        s.journal.put(
            "job_result", t + ":0", {"generation_status": "blocked", "phase": "preprocess"}
        )
    row = s.preflight(t, [iid])["jobs"][0]
    assert row["recovery_action"] == (
        "resume_or_reconcile_original_image_operation"
        if dangling
        else "inspect_frozen_inputs_and_preprocess"
    )
    with pytest.raises(RecoveryRejected, match=row["error_code"]):
        s.recover_analysis(t, [AnalysisRecoveryUpdate(image_id=iid, retry_kinds=["text"])], "stale")
    assert (
        not s.journal.records("analysis_recovery_request") and not p.analysis and not p.submissions
    )


async def test_parallel_recovery_cannot_bypass_intent(setup_recovery):
    s, w, p = setup_recovery
    iid = freeze(w.root, RunOptions())["jobs"][0]["image_id"]
    m = freeze(w.root, RunOptions(selected_image_ids=[iid]))
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    seed_analysis(
        s, m, "text", {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]}
    )
    u = AnalysisRecoveryUpdate(image_id=iid, retry_kinds=["text"])
    child = s.recover_analysis(t, [u], "first")["thread_id"]
    orig = p.analyze

    async def lose(body):
        p.analysis.append(body)
        raise httpx.ReadTimeout("private")

    p.analyze = lose
    await w.execute(s.manifest(child))
    token = s.preflight(child)["jobs"][0]["analysis"]["text"]["attempt_id"]
    parallel = freeze(w.root, RunOptions(selected_image_ids=[iid], concurrency=1))
    nt = parallel["thread_id"]
    s.journal.put("manifest", nt, parallel)
    assert nt != t and s.preflight(nt)["jobs"][0]["analysis"]["text"]["attempt_id"] == token
    with pytest.raises(RecoveryRejected, match="unknown"):
        s.recover_analysis(nt, [u], "second")
    await w.execute(parallel)
    assert len(p.analysis) == 1 and not p.submissions
    approved = AnalysisRecoveryUpdate(
        image_id=iid,
        retry_kinds=["text"],
        unknown_attempts={"text": token},
        accept_duplicate_charge=True,
    )
    linked = s.recover_analysis(child, [approved], "approved")["thread_id"]
    assert s.preflight(nt)["jobs"][0]["recovery_thread_id"] == linked
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(nt, [approved], "duplicate")
    assert len(p.analysis) == 1 and not p.submissions
    p.analyze = orig
    await w.execute(s.manifest(linked))
    assert len(p.analysis) == 3 and len(p.submissions) == 1
    await w.execute(parallel)
    assert len(p.analysis) == 3 and len(p.submissions) == 1


async def test_unresolved_batch_uses_one_destination_and_workspace(setup_recovery, tmp_path):
    from conftest import workspace

    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    ids = [job["image_id"] for job in m["jobs"][:2]]
    token = "b" * 64
    record = {
        "analysis_kind": "text",
        "attempts": 1,
        "image_ids": ids,
        "attempt_id": token,
        "in_flight": True,
    }
    s.journal.put("llm", "a" * 64, record)
    other = workspace.__wrapped__(tmp_path / "independent")
    s2 = Service(Settings(other, other))
    m2 = freeze(other, RunOptions())
    s2.journal.put("manifest", m2["thread_id"], m2)
    assert s2.preflight(m2["thread_id"])["jobs"][0]["status"] == "analysis_required"
    updates = [
        AnalysisRecoveryUpdate(
            image_id=iid,
            verified_text={"image_id": iid, "texts": []},
            unknown_attempts={"text": token},
        )
        for iid in ids
    ]
    with pytest.raises(RecoveryRejected, match="batch members"):
        s.recover_analysis(t, updates[:1], "partial")
    assert not s.journal.records("analysis_resolution")
    linked = s.recover_analysis(t, updates, "all")
    assert s.recover_analysis(t, updates, "all")["idempotent"]
    assert len(s.journal.records("analysis_resolution")) == 1
    assert len(s.manifest(linked["thread_id"])["jobs"]) == 2
    assert not p.analysis and not p.submissions


def test_unverifiable_nondefault_legacy_result_blocks_migration(setup_recovery):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    iid = child["jobs"][0]["image_id"]
    old = Service(Settings(w.root, w.root, max_output_tokens=1234))
    seed_analysis(old, child, "text", {"attempts": 1, "result": [{"image_id": iid, "texts": []}]})
    update = AnalysisRecoveryUpdate(image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare")
    with pytest.raises(RecoveryRejected, match="historical analysis result contract"):
        s.recover_analysis(parent["thread_id"], [update], "unknown-key")
    assert not s.journal.records("migration_link") and not p.analysis and not p.submissions


async def test_nondefault_contract_survives_new_limits(setup_recovery):
    s, w, p = setup_recovery
    m = freeze(w.root, RunOptions())
    job = prepare_reference(w.root, m["jobs"][0])
    state = GraphState(m["thread_id"], m, [job])
    for cap in [1234, 4096, None]:
        await ImageWorkflow(
            Settings(w.root, w.root, max_output_tokens=cap), s.journal, p
        ).describe_text(state)
    assert len(p.analysis) == 1 and p.analysis[0]["max_tokens"] == 1234
    assert (
        not s.journal.records("analysis_pending")
        and len(s.journal.records("analysis_contract")) == 1
    )


@pytest.mark.parametrize("kind", ["text", "visual"])
@pytest.mark.parametrize("entry", [0, 1])
@pytest.mark.parametrize("members", [False, True])
async def test_sparse_history_after_cap_change(setup_recovery, kind, entry, members):
    s, w, p = setup_recovery
    if kind == "visual":
        (w.root / "prompts/images_1.json").write_text(json.dumps([{"texts": []}, {}, {}]))
    parent, child = old_lineage(s)
    source = child["jobs"][0]
    iid = source["image_id"]
    old = Service(Settings(w.root, w.root, max_output_tokens=1234))
    record = (
        {"attempts": 1, "model": "gemini-3.8-flash"}
        if kind == "text"
        else {
            "attempts": 6,
            "model": "gemini-3.7-flash",
            "error": "LLM HTTP 503",
            "failure_history": [{"attempt": i, "http_status": 503} for i in range(1, 7)],
        }
    )
    if members and kind == "visual":
        record.update(analysis_kind=kind, image_ids=[iid])
    key = seed_analysis(old, child, kind, record)
    tid = child["thread_id"]
    original = old.preflight(tid)["jobs"][0]["analysis"][kind]
    assert original["status"] == ("blocked" if kind == "visual" else "outcome_unknown")
    target = (parent, child)[entry]["thread_id"]
    update = AnalysisRecoveryUpdate(image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare")
    with pytest.raises(RecoveryRejected, match="historical"):
        s.recover_analysis(target, [update], "unsafe")
    assert s.preflight(tid)["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert s.status(tid)["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert not s.journal.records("migration_link") and not s.journal.records(
        "analysis_recovery_request"
    )
    await w.execute(child)
    new = freeze(w.root, RunOptions(selected_image_ids=[iid], review_mode="vision"))
    await w.execute(new)
    with pytest.raises(RecoveryRejected, match="historical"):
        s.recover_analysis(
            new["thread_id"], [AnalysisRecoveryUpdate(image_id=iid, retry_kinds=[kind])], "parallel"
        )
    assert s.journal.get("llm", key) == record and not p.analysis and not p.submissions
    if kind == "visual":
        assert old.recover_analysis(target, [update], "no-reset")["status"] == "preflight_failed"
        update = update.model_copy(update={"retry_kinds": ["visual"]})
    else:
        update = update.model_copy(
            update={
                "retry_kinds": ["text"],
                "unknown_attempts": {"text": original["attempt_id"]},
                "accept_duplicate_charge": True,
            }
        )
    assert old.recover_analysis(target, [update], "confirmed")["auto_execute"] is False
    assert not p.analysis and not p.submissions


def test_sparse_cache_key_scopes_history(setup_recovery):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    old = Service(Settings(w.root, w.root, max_output_tokens=1234))
    key = seed_analysis(
        old,
        child,
        "visual",
        {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]},
    )
    old.journal.put(
        "job_result",
        child["thread_id"] + ":0",
        {"cache_key": key, "analysis_kind": "visual", "phase": "analysis"},
    )
    assert s.preflight(child["thread_id"])["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert "error_code" not in s.preflight(parent["thread_id"])["jobs"][1]
    assert old.preflight(child["thread_id"])["jobs"][0]["analysis"]["visual"]["attempts"] == 6
    assert not p.analysis and not p.submissions


def break_destination(s, parent, kind, fault):
    from image_replicator.storage import digest

    j = s.journal
    t = parent["thread_id"]
    child = copy.deepcopy(parent)
    child.pop("thread_id")
    child["parent_thread_id"] = "b" * 64 if fault == "reverse" else t
    child["jobs"] = child["jobs"][:1]
    job = child["jobs"][0]
    if fault == "wrong":
        job["image_id"] = "other"
    if fault == "outside":
        job["path"] = str(s.settings.workspace.parent / "elsewhere.png")
    if kind == "migration_link":
        child["options"]["image_model"] = "gpt-image-2.6-flare"
        child["migration_sources"] = {job["image_id"]: t if fault != "source" else "a" * 64}
    dest = child["thread_id"] = digest(child)
    if fault != "missing":
        j.put("manifest", dest, child)
    j.put(kind, t + ":0", {"recovery_thread_id": dest})
    if fault == "cycle":
        j.put("analysis_recovery_link", dest + ":0", {"recovery_thread_id": t})
    return dest


@pytest.mark.parametrize("kind", ["analysis_recovery_link", "migration_link"])
@pytest.mark.parametrize("fault", ["missing", "reverse", "cycle", "wrong", "outside"])
def test_bad_destination_is_per_image(setup_recovery, kind, fault):
    s, w, p = setup_recovery
    parent, _ = old_lineage(s)
    t = parent["thread_id"]
    if kind == "migration_link":
        with s.journal.connect() as db:
            db.execute("DELETE FROM records WHERE kind='analysis_recovery_link'")
    dest = break_destination(s, parent, kind, fault)
    router = WorkspaceRouter(s.settings)
    for result in (s.preflight(t), s.status(t)):
        jobs = router.expose(s, result)["jobs"]
        assert jobs[0]["error_code"] == "broken_recovery_link" and len(jobs) == 3
        assert "recovery_run_id" not in jobs[0] and "recovery_thread_id" not in jobs[0]
        assert jobs[1].get("error_code") != "broken_recovery_link"
    assert all(v["thread_id"] != dest for _, v in router.registry.records("binding"))
    assert not p.analysis and not p.submissions


def test_destination_disappears_before_expose(setup_recovery):
    s, _, _ = setup_recovery
    parent, child = old_lineage(s)
    report = s.preflight(parent["thread_id"])
    assert report["jobs"][0]["status"] == "recovery_prepared"
    with s.journal.connect() as db:
        db.execute("DELETE FROM records WHERE kind='manifest' AND key=?", (child["thread_id"],))
    router = WorkspaceRouter(s.settings)
    jobs = router.expose(s, report)["jobs"]
    assert len(jobs) == 3 and jobs[0]["error_code"] == "broken_recovery_link"
    assert len(router.registry.records("binding")) == 1


def test_sparse_two_kinds_and_member_evidence(setup_recovery):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    job = child["jobs"][0]
    for kind in ("text", "visual"):
        seed_analysis(s, child, kind, {"attempts": 1, "model": "gemini-3.8-flash"})
    row = s.preflight(child["thread_id"])["jobs"][0]
    assert len({v["attempt_id"] for v in row["analysis"].values()}) == 2
    s.journal.put(
        "llm",
        "f" * 64,
        {
            "attempts": 1,
            "analysis_kind": "text",
            "members": [{k: job[k] for k in ("image_id", "source", "sha256")}],
            "attempt_id": "e" * 64,
        },
    )
    from image_replicator.analysis import pending_attempt

    assert s.preflight(child["thread_id"])["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert pending_attempt(s.settings, s.journal, "text", [job])["attempt_id"] == "e" * 64
    assert pending_attempt(s.settings, s.journal, "text", parent["jobs"][1:]) is None
    assert not p.analysis and not p.submissions


@pytest.mark.parametrize("verified", [True, False])
@pytest.mark.parametrize("cap", [1234, None])
async def test_stage9_frozen_evidence(setup_recovery, verified, cap):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    iid = child["jobs"][0]["image_id"]
    old = Settings(w.root, w.root, max_output_tokens=1234)
    data = dict(image_id=iid, texts=[])
    record = (
        dict(attempts=1, model="gemini-3.8-flash") if verified else dict(attempts=1, result=[data])
    )
    key = seed_analysis(Service(old), child, "text", record)
    opts = {}
    if verified:
        token = Service(old).preflight(child["thread_id"])["jobs"][0]["analysis"]["text"][
            "attempt_id"
        ]
        opts = dict(unknown_attempts={"text": token}, verified_text=data)
    u = AnalysisRecoveryUpdate(
        image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare", **opts
    )
    t = Service(old).recover_analysis(parent["thread_id"], [u], "move")["thread_id"]
    cfg = Settings(w.root, w.root, max_output_tokens=cap, poll_seconds=0)
    row = Service(cfg).preflight(t)["jobs"][0]
    assert row["analysis"]["text"]["status"] == "succeeded"
    from unittest.mock import AsyncMock

    p.query = AsyncMock(wraps=p.query)
    p.download = AsyncMock(wraps=p.download)
    for _ in range(2):
        result = await ImageWorkflow(cfg, s.journal, p).execute(Service(cfg).manifest(t))
        assert len(result["artifacts"]) == 1
    assert p.query.await_count == p.download.await_count == 1 and not s.journal.records("review")
    assert [a["response_format"]["json_schema"]["name"] for a in p.analysis] == ["visual_batch"]
    assert len(p.submissions) == 1 and s.journal.get("llm", key) == record


@pytest.mark.parametrize("migration", [True, False])
async def test_stage9_forward_loss(setup_recovery, migration):
    s, w, p = setup_recovery
    if migration:
        _, m = old_lineage(s)
        opts = dict(target_image_model="zhenzhen-image-g-v2.6-flare")
    else:
        m = freeze(w.root, RunOptions())
        s.journal.put("manifest", m["thread_id"], m)
        seed_analysis(
            s, m, "text", dict(attempts=6, failure_history=[dict(attempt=6, http_status=503)])
        )
        opts = dict(retry_kinds=["text"])
    t = m["thread_id"]
    u = AnalysisRecoveryUpdate(image_id=m["jobs"][0]["image_id"], **opts)
    prepared = s.recover_analysis(t, [u], "first")
    target = prepared["thread_id"]
    assert s.recover_analysis(t, [u], "first")["thread_id"] == target
    with pytest.raises(RecoveryRejected):
        s.recover_analysis(t, [u], "different")
    with s.journal.connect() as db:
        db.execute(
            "DELETE FROM records WHERE kind=? AND key=?",
            ("migration_link" if migration else "analysis_recovery_link", t + ":0"),
        )
    router = WorkspaceRouter(s.settings)
    with pytest.raises(RecoveryRejected, match="broken_recovery_link"):
        router.expose(s, prepared)
    assert not router.registry.records("binding")
    for tid in (t, target):
        for view in (Service(s.settings).status, s.preflight):
            assert view(tid)["jobs"][0]["error_code"] == "broken_recovery_link"
    for rid in ("first", "other"):
        with pytest.raises(RecoveryRejected, match="broken_recovery_link"):
            s.recover_analysis(t, [u], rid)
    assert (await w.execute(s.manifest(target)))["status"] == "blocked"
    assert (
        not p.analysis
        and not p.submissions
        and len(s.journal.records("analysis_recovery_request")) == 1
    )


def test_stage9_prepare_race_rolls_back(setup_recovery, monkeypatch):
    from image_replicator import recovery

    s, _, p = setup_recovery
    _, child = old_lineage(s)
    t = child["thread_id"]
    original = recovery.preflight

    def changed(*args):
        report = original(*args)
        s.journal.put("run_job", t + ":0", {})
        return report

    monkeypatch.setattr(recovery, "preflight", changed)
    u = AnalysisRecoveryUpdate(
        image_id=child["jobs"][0]["image_id"], target_image_model="zhenzhen-image-g-v2.6-flare"
    )
    with pytest.raises(RecoveryRejected, match="evidence changed"):
        s.recover_analysis(t, [u], "race")
    assert len(s.journal.records("manifest")) == 2
    assert not s.journal.records("analysis_recovery_request") and not s.journal.records(
        "migration_link"
    )
    assert not p.analysis and not p.submissions


@pytest.mark.parametrize(
    "receipt,expected",
    [
        (None, "analysis_required"),
        (dict(status="new", attempts=0), "analysis_required"),
        (dict(status="new", attempts=0, task_id=[], result=False), "missing_image_receipt"),
        (dict(status="pending", attempts=1, task_id=[]), "missing_image_receipt"),
        (dict(status="pending", attempts=1, task_id="pending"), "image_operation_exists"),
        (dict(status="downloaded", attempts=1, task_id="downloaded"), "image_operation_exists"),
    ],
)
def test_stage9_receipt_matrix(setup_recovery, receipt, expected):
    from image_replicator.postprocessing import recover_postprocessing

    s, _, p = setup_recovery
    _, child = old_lineage(s)
    t = child["thread_id"]
    iid = child["jobs"][0]["image_id"]
    u = AnalysisRecoveryUpdate(image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare")
    if receipt is not None:
        s.journal.put("run_job", t + ":0", {"key": "f" * 64})
        s.journal.put("image", "f" * 64, receipt)
    row = s.preflight(t)["jobs"][0]
    if expected == "analysis_required":
        assert row["status"] == "blocked"
        assert row["recovery_action"] == "prepare_unsubmitted_images_with_seedance_and_authorize"
        assert row["analysis"]["text"]["status"] == expected
        assert s.recover_analysis(t, [u], "move")["status"] == "recovery_prepared"
    else:
        assert row.get("error_code", row["status"]) == expected
        with pytest.raises(RecoveryRejected):
            s.recover_analysis(t, [u], "move")
        assert not s.journal.records("migration_link")
        if expected == "missing_image_receipt":
            for item in (
                s.status(t)["jobs"][0],
                recover_postprocessing(s, child, [iid])["jobs"][0],
            ):
                for field in (
                    "error_code",
                    "conflict_thread_id",
                    "conflict_index",
                    "recovery_action",
                ):
                    assert item[field] == row[field]
    assert not p.analysis and not p.submissions


@pytest.mark.parametrize("shape", ["image_ids", "members", "invalid"])
async def test_stage10_partial_intent(setup_recovery, shape):
    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    job = child["jobs"][0]
    iid = job["image_id"]
    old = Service(Settings(w.root, w.root, max_output_tokens=1234))
    record = dict(attempts=1, model="gemini-3.8-flash", image_ids=[iid])
    if shape == "members":
        record.pop("image_ids")
        record["members"] = [{k: job[k] for k in ("source", "sha256", "image_id")}]
    elif shape == "invalid":
        record["analysis_kind"] = "missing"
    key = seed_analysis(old, child, "text", record)
    t = child["thread_id"]
    assert old.preflight(t)["jobs"][0]["error_code"] == "analysis_outcome_unknown"
    assert s.preflight(t)["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert s.status(t)["jobs"][0]["error_code"] == "unverified_analysis_history"
    assert s.preflight(parent["thread_id"])["jobs"][1]["analysis"]["text"]["attempts"] == 0
    for source in (parent, child):
        with pytest.raises(RecoveryRejected, match="historical"):
            s.recover_analysis(
                source["thread_id"],
                [
                    AnalysisRecoveryUpdate(
                        image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare"
                    )
                ],
                "move",
            )
    new = freeze(w.root, RunOptions(selected_image_ids=[iid]))
    assert (await w.execute(new))["status"] == "blocked"
    assert not p.analysis and not p.submissions and s.journal.get("llm", key) == record


def test_stage10_target_receipt(setup_recovery):
    s, w, p = setup_recovery
    parent, m = old_lineage(s)
    t = m["thread_id"]
    u = AnalysisRecoveryUpdate(
        image_id=m["jobs"][0]["image_id"], target_image_model="zhenzhen-image-g-v2.6-flare"
    )
    prepared = s.recover_analysis(t, [u], "move")
    target = prepared["thread_id"]
    stale = s.preflight(t)
    s.journal.put("run_job", target + ":0", {})
    router = WorkspaceRouter(s.settings)
    with pytest.raises(RecoveryRejected, match="missing_image_receipt"):
        router.expose(s, prepared)
    assert not router.registry.records("binding")
    for report in [
        stale,
        *[
            view(tid)
            for tid in [parent["thread_id"], t, target]
            for view in [s.preflight, s.status]
        ],
    ]:
        row = router.expose(s, report)["jobs"][0]
        assert row.get("error_code") == "missing_image_receipt" and "recovery_run_id" not in row
        assert row["conflict_thread_id"] == target and row["conflict_index"] == 0
    for rid in ("move", "different"):
        with pytest.raises(RecoveryRejected, match="missing_image_receipt"):
            Service(s.settings).recover_analysis(t, [u], rid)
    assert (
        len(s.journal.records("analysis_recovery_request")) == 1
        and not p.analysis
        and not p.submissions
    )


@pytest.mark.parametrize(
    "attempts,history",
    [
        (0, [{"task_id": "old", "result": {"status": "SUCCESS"}}]),
        (0, [{"task_id": "old", "result": {"status": "FAILURE"}}]),
        (1, [{"task_id": "old", "result": {"status": "SUCCESS"}}]),
        (1, [{"task_id": "old", "result": {"status": "FAILURE", "task_id": "other"}}]),
        (1, False),
        (1, [None]),
        (2, [{"task_id": "old", "result": {"status": "FAILURE"}}] * 2),
    ],
)
async def test_stage10_bad_history(setup_recovery, attempts, history):
    s, w, p = setup_recovery
    _, m = old_lineage(s)
    t = m["thread_id"]
    iid = m["jobs"][0]["image_id"]
    record = dict(status="new", attempts=attempts, history=history)
    s.journal.put("run_job", t + ":0", {"key": "a" * 64})
    s.journal.put("image", "a" * 64, record)
    assert s.preflight(t)["jobs"][0].get("error_code") == "missing_image_receipt"
    with pytest.raises(RecoveryRejected, match="missing_image_receipt"):
        s.recover_analysis(
            t,
            [
                AnalysisRecoveryUpdate(
                    image_id=iid, target_image_model="zhenzhen-image-g-v2.6-flare"
                )
            ],
            "bad",
        )
    assert (await w.execute(freeze(w.root, RunOptions(selected_image_ids=[iid]))))[
        "status"
    ] == "blocked"
    assert not p.analysis and not p.submissions and s.journal.get("image", "a" * 64) == record


async def test_t8_non_square_verified_analysis_survives_new_canvas(setup_recovery):
    from image_replicator.storage import digest

    s, w, p = setup_recovery
    Image.new("RGB", (790, 857)).save(w.root / "references/images_1/1.png")
    m = freeze(w.root, RunOptions())
    m.pop("thread_id")
    m["options"]["image_model"] = "gpt-image-2.6-flare"
    m["jobs"] = m["jobs"][:1]
    m["jobs"][0].pop("canvas_model", None)
    iid = m["jobs"][0]["image_id"]
    tid = m["thread_id"] = digest(m)
    s.journal.put("manifest", tid, m)
    record = {"attempts": 1, "result": [{"image_id": iid, "texts": []}]}
    key = seed_analysis(s, m, "text", record, model="gemini-4-hydrogen")
    update = AnalysisRecoveryUpdate(image_id=iid, target_image_model="zhenzhen-image-nb-3")
    migrated = s.recover_analysis(tid, [update], "move")
    assert migrated["status"] == "recovery_prepared", migrated
    assert not p.analysis and not p.submissions
    child = s.manifest(migrated["thread_id"])
    result = await w.execute(child)
    assert result["generation_complete"], result
    assert [b["response_format"]["json_schema"]["name"] for b in p.analysis] == ["visual_batch"]
    assert s.journal.get("llm", key) == record and len(p.submissions) == 1
    with Image.open(w.root / result["artifacts"][0]) as img:
        assert img.size == (790, 857)


@pytest.mark.parametrize("reason", ["images", "prompt", "bytes"])
async def test_nb_preflight_limits_before_analysis(setup_recovery, reason):
    service, workflow, provider = setup_recovery
    manifest = freeze(workflow.root, RunOptions(image_model="zhenzhen-image-nb-3-lowprice"))
    manifest["jobs"] = manifest["jobs"][:1]
    if reason == "images":
        manifest["products"] *= 14
    elif reason == "bytes":
        path = workflow.root / "oversize.png"
        path.write_bytes(bytes(10 * 1024 * 1024 + 1))
        manifest["products"][0]["path"] = str(path)
    else:
        manifest["jobs"][0]["delta"].update(texts=[], scene="x" * 5001)
    service.journal.put("manifest", manifest["thread_id"], manifest)
    row = service.preflight(manifest["thread_id"])["jobs"][0]
    assert row["error_code"] == "model_input_limit" and row["status"] == "blocked"
    result = await workflow.execute(manifest)
    assert not result["generation_complete"] and not provider.analysis and not provider.submissions


@pytest.mark.parametrize("cached", ["text", "visual", None])
@pytest.mark.parametrize("over_limit", [True, False])
async def test_lowprice_partial_analysis_budget(setup_recovery, cached, over_limit):
    from image_replicator.inputs import inspect_images
    from image_replicator.provider import PRIMARY_MODEL

    service, workflow, provider = setup_recovery
    root = workflow.root
    Image.new("RGB", (790, 857)).save(root / "references/images_1/1.png")
    iid = inspect_images(root)[0]["image_id"]
    delta = {"instruction": "暖橙配色，保留整体布局。"}
    (root / "prompts/images_1.json").write_text(canonical([delta] * 3), encoding="utf-8")
    options = RunOptions(image_model="zhenzhen-image-nb-3-lowprice", selected_image_ids=[iid])
    manifest = freeze(root, options)
    tid = manifest["thread_id"]
    service.journal.put("manifest", tid, manifest)
    texts = [
        {
            "content": f"第{i}条：厨房清洁演示",
            "css": "font-size:28px; color:#999",
            "box": {"x": 20.0, "y": i * 24.0, "width": 100.0, "height": 25.0},
        }
        for i in range(34 if over_limit and cached != "visual" else 12)
    ]
    scene = "清洁演示" * 1000 if over_limit and cached == "visual" else "清洁演示"
    results = {"text": {"texts": texts}, "visual": {"scene": scene}}
    if cached:
        record = {"attempts": 1, "result": [{"image_id": iid, **results[cached]}]}
        key = seed_analysis(service, manifest, cached, record, model=PRIMARY_MODEL)

    prepared, calls = [], []

    async def prepare(body):
        prepared.append(body["model"])
        return body

    async def analyze(body):
        kind = body["response_format"]["json_schema"]["name"].removesuffix("_batch")
        calls.append(kind)
        return canonical({"images": [{"image_id": iid, **results[kind]}]})

    provider.prepare_request = prepare
    provider.analyze = analyze
    pre = service.preflight(tid)["jobs"][0]
    result = await workflow.execute(manifest)
    if cached:
        assert service.journal.get("llm", key) == record
    if over_limit:
        assert calls == ([] if cached else ["text"])
        assert prepared == ([] if cached else [PRIMARY_MODEL])
        assert not provider.submissions
        assert service.journal.get("job_result", tid + ":0")["error_code"] == "model_input_limit"
        if cached:
            assert pre["status"] == "blocked" and pre["error_code"] == "model_input_limit"
    else:
        assert pre["status"] == "analysis_required"
        assert calls == [kind for kind in results if kind != cached]
        assert result["generation_complete"] and len(provider.submissions) == 1


@pytest.mark.parametrize("size", [5000, 5001])
async def test_lowprice_cached_text_minimum_scene(setup_recovery, size):
    from image_replicator.design import generation_prompt, resolve_design
    from image_replicator.inputs import inspect_images
    from image_replicator.provider import PRIMARY_MODEL

    service, workflow, provider = setup_recovery
    model = "zhenzhen-image-nb-3-lowprice"
    iid = inspect_images(workflow.root)[0]["image_id"]
    options = RunOptions(image_model=model, selected_image_ids=[iid])
    manifest = freeze(workflow.root, options)
    job = prepare_reference(workflow.root, manifest["jobs"][0])
    text = {"image_id": job["image_id"], "texts": []}
    plan = resolve_design(job, manifest["product_context"], text, {"scene": "x"})
    extra = size - len(generation_prompt(plan, job["transform"], model))
    (workflow.root / "prompts/images_1.json").write_text(
        canonical([{"instruction": "橙" * extra}, {}, {}]), encoding="utf-8"
    )
    manifest = freeze(workflow.root, options)
    tid = manifest["thread_id"]
    service.journal.put("manifest", tid, manifest)
    seed_analysis(service, manifest, "text", {"attempts": 1, "result": [text]}, model=PRIMARY_MODEL)

    async def shortest_scene(body):
        provider.analysis.append(body)
        return canonical({"images": [{"image_id": job["image_id"], "scene": "x"}]})

    provider.analyze = shortest_scene
    pre = service.preflight(tid)["jobs"][0]
    result = await workflow.execute(manifest)
    if size == 5000:
        assert pre["status"] == "analysis_required" and result["generation_complete"]
        assert len(provider.analysis) == 1 and len(provider.submissions[0]["prompt"]) == size
    else:
        assert not provider.analysis and not provider.submissions
        assert pre["error_code"] == "model_input_limit"


async def test_follow_existing_t8_migration_to_seedance(setup_recovery):
    from image_replicator.storage import digest

    s, w, p = setup_recovery
    parent, child = old_lineage(s)
    iid = child["jobs"][0]["image_id"]
    tid = child["thread_id"]
    mid = copy.deepcopy(child)
    mid.pop("thread_id")
    mid["parent_thread_id"] = tid
    mid["options"]["image_model"] = "gpt-image-2.6-sunburst"
    mid["migration_sources"] = {iid: tid}
    next_id = mid["thread_id"] = digest(mid)
    s.journal.put("manifest", next_id, mid)
    s.journal.put("migration_link", tid + ":0", {"recovery_thread_id": next_id})
    assert (
        s.preflight(next_id)["jobs"][0]["recovery_action"]
        == "prepare_unsubmitted_images_with_seedance_and_authorize"
    )
    u = AnalysisRecoveryUpdate(image_id=iid, target_image_model="zhenzhen-image-nb-3")
    moved = s.recover_analysis(next_id, [u], "explicit")
    assert moved["status"] == "recovery_prepared" and not p.submissions
    for source, target in (
        (parent["thread_id"], tid),
        (tid, next_id),
        (next_id, moved["thread_id"]),
    ):
        assert s.preflight(source)["jobs"][0]["recovery_thread_id"] == target
    assert (await w.execute(s.manifest(moved["thread_id"])))["generation_complete"]
    assert len(p.submissions) == 1
