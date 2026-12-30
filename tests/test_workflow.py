import base64
import io
import json
from functools import partial
from pathlib import Path

import pytest
from PIL import Image

from image_replicator.config import Settings
from image_replicator.inputs import freeze as freeze_inputs
from image_replicator.models import RunOptions
from image_replicator.provider import (
    LLMHTTPFailure,
    ProviderFailure,
    SafeToRetry,
    SubmissionUnknown,
)
from image_replicator.storage import Journal, atomic_write
from image_replicator.workflow import Workflow

# These regressions deliberately exercise the retained v1 graph and operation keys.
freeze = partial(freeze_inputs, version=1)


class FakeProvider:
    async def prepare_request(self, body):
        return body

    def __init__(self):
        self.analysis = []
        self.submissions = []
        self.download_fail = False
        self.submit_error = None
        self.misorder = False
        self.fail_primary = False

    async def analyze(self, body):
        self.analysis.append(body)
        if self.fail_primary and body["model"] == "zhenzhen/gm-4-hydrogen":
            raise ProviderFailure("Temporary LLM failure")
        ids = [
            json.loads(p["text"])["image_id"]
            for p in body["messages"][1]["content"]
            if p["type"] == "text"
        ]
        if self.misorder:
            ids = list(reversed(ids))
        is_text = body["response_format"]["json_schema"]["name"] == "text_batch"
        return json.dumps(
            {
                "images": [
                    {
                        "image_id": id,
                        **(
                            {"texts": []}
                            if is_text
                            else {"scene": "A product centered against a white background"}
                        ),
                    }
                    for id in ids
                ]
            }
        )

    async def submit(self, body):
        self.submissions.append(body)
        if self.submit_error:
            raise self.submit_error
        return "task_" + str(len(self.submissions))

    async def query(self, task_id):
        index = int(task_id.split("_")[1]) - 1
        image = Image.new(
            "RGB",
            Image.open(
                io.BytesIO(base64.b64decode(self.submissions[index]["images"][0].split(",")[1]))
            ).size,
            "red",
        )
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        return {
            "status": "SUCCESS",
            "task_id": task_id,
            "data": {"data": [{"b64_json": base64.b64encode(stream.getvalue()).decode()}]},
        }

    async def download(self, item, target):
        if self.download_fail:
            raise ProviderFailure("Download unavailable")
        atomic_write(target, base64.b64decode(item["b64_json"]))


@pytest.fixture
def setup(workspace, monkeypatch):
    async def no_delay(_):
        pass

    monkeypatch.setattr("image_replicator.workflow.asyncio.sleep", no_delay)
    manifest = freeze(workspace, RunOptions())
    settings = Settings(workspace, workspace, 10, 10_000_000, 8000, poll_seconds=0)
    journal = Journal(workspace / ".replicator/journal.sqlite")
    provider = FakeProvider()
    return Workflow(settings, journal, provider), manifest, provider


async def test_full_graph_and_sqlite_resume(setup):
    workflow, manifest, provider = setup
    result = await workflow.execute(manifest)
    assert len(result["artifacts"]) == 3
    assert len(provider.analysis) == 2  # text + visual, each batches all 3 images
    assert len(provider.submissions) == 3
    assert [Path(p).name for p in result["artifacts"]] == [
        "images_1_001_task_1.png",
        "images_1_002_task_2.png",
        "images_1_003_task_3.png",
    ]
    fresh_workflow = Workflow(workflow.settings, workflow.journal, provider)
    again = await fresh_workflow.execute(manifest)
    assert again["artifacts"] == result["artifacts"]
    assert len(provider.submissions) == 3
    assert len(provider.analysis) == 2


async def test_terminal_llm_http_failure_blocks_unchanged_resume(setup):
    workflow, manifest, provider = setup
    calls = []

    async def reject(body):
        calls.append(body)
        raise LLMHTTPFailure(400, "test-diagnostic-id")

    provider.analyze = reject
    with pytest.raises(ProviderFailure, match="HTTP 400"):
        await workflow.execute(manifest)
    before = len(calls)
    assert 1 <= before <= 2  # Independent text and visual nodes, one request each.
    with pytest.raises(ProviderFailure, match="HTTP 400"):
        await Workflow(workflow.settings, workflow.journal, provider).execute(manifest)
    assert len(calls) == before
    assert provider.submissions == []


@pytest.mark.parametrize(
    "family", ["zhenzhen-image-g-v2.6-flare", "zhenzhen-image-g-v2.6-sunburst"]
)
async def test_routes_actual_canvas_and_retains_model_on_resume(setup, family):
    workflow, _, provider = setup
    for name, size in [("1.png", (1024, 1024)), ("2.png", (2049, 2048)), ("10.png", (4096, 2016))]:
        Image.new("RGB", size, "blue").save(workflow.root / "references/images_1" / name)
    manifest = freeze(workflow.root, RunOptions(image_model=family))
    provider.download_fail = True
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    expected = [family] * 3
    sent = expected.copy()
    if family.endswith("flare"):
        sent[2] = family
    assert [body["model"] for body in provider.submissions] == sent
    # The 2049px source is resized to a 2048px canvas: route by the canvas, not source.
    assert provider.submissions[1]["size"] == "2048x2048"
    assert provider.submissions[2]["size"].startswith("3840x")
    assert [b["resolution"] for b in provider.submissions] == ["1k", "2k", "4k"]
    for index, model in enumerate(expected):
        link = workflow.journal.get("run_job", f"{manifest['thread_id']}:{index}")
        assert workflow.journal.get("image", link["key"])["model"] == model
    provider.download_fail = False
    await Workflow(workflow.settings, workflow.journal, provider).execute(manifest)
    assert len(provider.submissions) == 3


async def test_legacy_unknown_operation_is_not_resubmitted_after_routing_change(setup):
    workflow, _, provider = setup
    Image.new("RGB", (2048, 1024), "blue").save(workflow.root / "references/images_1/1.png")
    manifest = freeze(workflow.root, RunOptions())
    provider.submit_error = SubmissionUnknown("Lost receipt")
    with pytest.raises(SubmissionUnknown):
        await workflow.execute(manifest)
    for index in range(3):
        link = workflow.journal.get("run_job", f"{manifest['thread_id']}:{index}")
        record = workflow.journal.get("image", link["key"])
        record.pop("model")  # Legacy journal entries did not store a resolved model.
        workflow.journal.put("image", link["key"], record)
    with pytest.raises(SubmissionUnknown):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 3


async def test_download_failure_does_not_repeat_paid_submission(setup):
    workflow, manifest, provider = setup
    provider.download_fail = True
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 3
    provider.download_fail = False
    result = await Workflow(workflow.settings, workflow.journal, provider).execute(manifest)
    assert len(result["artifacts"]) == 3
    assert len(provider.submissions) == 3


async def test_ambiguous_submission_is_never_replayed(setup):
    workflow, manifest, provider = setup
    provider.submit_error = SubmissionUnknown("Connection lost after request")
    with pytest.raises(SubmissionUnknown):
        await workflow.execute(manifest)
    count = len(provider.submissions)
    provider.submit_error = None
    with pytest.raises(SubmissionUnknown):
        await Workflow(workflow.settings, workflow.journal, provider).execute(manifest)
    assert len(provider.submissions) == count


async def test_proven_preconnect_failure_max_three(setup):
    workflow, manifest, provider = setup
    provider.submit_error = SafeToRetry("No connection")
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 9
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 9


async def test_llm_fallback_after_three(setup):
    workflow, manifest, provider = setup
    provider.fail_primary = True
    await workflow.execute(manifest)
    models = [b["model"] for b in provider.analysis]
    assert models.count("zhenzhen/gm-4-hydrogen") == 6
    assert models.count("zhenzhen/gm-helium") == 2


async def test_reordered_outputs_fail_before_generation(setup):
    workflow, manifest, provider = setup
    provider.misorder = True
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert not provider.submissions
    count = len(provider.analysis)
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.analysis) == count


async def test_known_terminal_failure_retries_within_total_budget(setup):
    workflow, manifest, provider = setup

    async def failure(task_id):
        return {"status": "FAILURE", "task_id": task_id}

    provider.query = failure
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 9
    for index in range(3):
        link = workflow.journal.get("run_job", f"{manifest['thread_id']}:{index}")
        record = workflow.journal.get("image", link["key"])
        assert record["status"] == "failed"
        assert len(record["history"]) == 3
    with pytest.raises(ProviderFailure):
        await workflow.execute(manifest)
    assert len(provider.submissions) == 9


async def test_changed_delta_reuses_base_analysis(setup):
    workflow, manifest, provider = setup
    await workflow.execute(manifest)
    (workflow.root / "prompts/images_1.json").write_text('[{}, {}, {"instruction": "red"}]')
    updated = freeze(workflow.root, RunOptions())
    assert updated["thread_id"] != manifest["thread_id"]
    await workflow.execute(updated)
    assert len(provider.analysis) == 2
    assert len(provider.submissions) == 4  # only the modified job is regenerated


async def test_configured_batch_limit(setup):
    from dataclasses import replace

    workflow, manifest, provider = setup
    workflow.settings = replace(workflow.settings, max_batch_images=2)
    await workflow.execute(manifest)
    assert len(provider.analysis) == 4
    assert all(len(body["messages"][1]["content"]) <= 4 for body in provider.analysis)


async def test_cross_process_execution_lock(setup):
    import portalocker

    workflow, manifest, provider = setup
    with portalocker.Lock(str(workflow.root / ".replicator/execution.lock"), timeout=0):
        with pytest.raises(ValueError, match="active workflow"):
            await workflow.execute(manifest)
    assert not provider.submissions


async def test_crash_after_intent_before_receipt_blocks_resubmission(setup):
    workflow, manifest, provider = setup
    provider.submit_error = SubmissionUnknown("Crash")
    with pytest.raises(SubmissionUnknown):
        await workflow.execute(manifest)
    for index in range(3):
        link = workflow.journal.get("run_job", f"{manifest['thread_id']}:{index}")
        record = workflow.journal.get("image", link["key"])
        record["status"] = "submitting"  # simulate power loss before writing exception status
        workflow.journal.put("image", link["key"], record)
    count = len(provider.submissions)
    with pytest.raises(SubmissionUnknown):
        await workflow.execute(manifest)
    assert len(provider.submissions) == count


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize(
    "family", ["zhenzhen-image-g-v2.6-flare", "zhenzhen-image-g-v2.6-sunburst"]
)
async def test_mixed_batch_routes_and_receipts(setup, version, family):
    from image_replicator.server import Service
    from image_replicator.workflow_v2 import ImageWorkflow

    workflow, _, provider = setup
    for file, size in zip(["1", "2", "10"], [(1024, 960), (1280, 768), (2064, 1024)], strict=True):
        Image.new("RGB", size).save(workflow.root / f"references/images_1/{file}.png")
    manifest = freeze_inputs(
        workflow.root, RunOptions(image_model=family, concurrency=1), version=version
    )
    workflow.journal.put("manifest", manifest["thread_id"], manifest)
    if version == 2:
        workflow = ImageWorkflow(workflow.settings, workflow.journal, provider)
    result = await workflow.execute(manifest)
    rows = Service(workflow.settings).status(manifest["thread_id"])["jobs"]
    assert [j["model"] for j in rows] == [family] * 3
    sent = [family] * 3
    assert [j["request_model"] for j in rows] == sent
    assert [b["model"] for b in provider.submissions] == sent
    assert [b["size"] for b in provider.submissions] == ["1024x960", "1280x768", "2064x1024"]
    for path, size in zip(
        result["artifacts"], [(1024, 960), (1280, 768), (2064, 1024)], strict=True
    ):
        with Image.open(workflow.root / path) as im:
            assert im.size == size


async def test_legacy_image_receipts(setup):
    from image_replicator.models import GraphState

    workflow, manifest, provider = setup
    manifest["options"]["image_model"] = "gpt-image-2.5-flare"
    job = manifest["jobs"][0]
    state = GraphState(manifest["thread_id"], manifest, [job], prompts=["x"])
    job["transform"] = {"canvas": [1024, 1024]}
    key = workflow.operation_key(state, 0)
    with pytest.raises(ProviderFailure, match="Seedance"):
        await workflow.generate_one(state, 0)
    workflow.journal.put("image", key, {"status": "unknown", "attempts": 1})
    with pytest.raises(SubmissionUnknown):
        await workflow.generate_one(state, 0)
    queries = []

    async def query(task):
        queries.append(task)
        return {"status": "SUCCESS", "data": {"data": [{"b64_json": "YQ=="}]}}

    provider.query = query
    workflow.journal.put("image", key, {"status": "pending", "attempts": 1, "task_id": "old"})
    for _ in range(2):
        with pytest.raises(ProviderFailure, match="T8"):
            await workflow.generate_one(state, 0)
    assert not queries and not provider.submissions


async def test_v1_without_checkpoint_isolated_receipts(setup):
    from image_replicator.server import Service
    from image_replicator.storage import digest

    workflow, _, provider = setup
    for n in range(11, 16):
        Image.new("RGB", (32, 32), "green").save(workflow.root / f"references/images_1/{n}.png")
    m = freeze(workflow.root, RunOptions())
    m["options"]["image_model"] = "gpt-image-2.5-flare"
    for job in m["jobs"]:
        job["delta"].update(texts=[], scene="fixture")
    m.pop("thread_id")
    t = m["thread_id"] = digest(m)
    keys = await v1_keys(workflow, m)
    journal = workflow.journal
    journal.put("manifest", t, m)
    calls = []

    async def query(task):
        calls.append(("query", task))
        return {"task_id": task, "status": "SUCCESS", "data": {"data": [{}]}}

    async def download(item, path):
        calls.append(("download", None))
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1024, 1024)).save(path, format="PNG")

    provider.query = query
    provider.download = download
    for i, status in enumerate(
        ["pending", "success", "downloaded", "unknown", "pending", "pending", "success"]
    ):
        key = keys[i]
        journal.put("run_job", f"{t}:{i}", {"key": key})
        row = {"attempts": 1, "status": status, "task_id": f"task_{i}"}
        if i == 1:
            row["result"] = {"task_id": "task_1", "data": {"data": [{}]}}
        if i == 2:
            await download({}, workflow.root / f".replicator/raw/{key}.image")
            calls.clear()
        if i == 4:
            row["task_id"] = "../bad"
        if i == 5:
            row["transform"] = {"canvas": [1, 1]}
        if i == 6:
            row["result"] = {"task_id": "other"}
        journal.put("image", key, row)
    import hashlib

    snapshots = []
    for _ in range(2):
        result = await Workflow(workflow.settings, journal, provider).execute(m)
        snapshots.append(
            [
                hashlib.sha256((workflow.root / name).read_bytes()).hexdigest()
                for name in result["artifacts"]
            ]
        )
        assert snapshots[0] == snapshots[-1]
        assert result["status"] == "partial" and len(result["artifacts"]) == 1
        assert not calls
        assert not provider.analysis and not provider.submissions
        rows = Service(workflow.settings).status(t)["jobs"]
        assert all(j["generation_status"] == "blocked" for j in rows[3:])
    assert journal.get("manifest", t) == m


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("same_key", [True, False])
async def test_v1_conflicting_owners_before_first_query(setup, reverse, same_key):
    from image_replicator.server import Service
    from image_replicator.storage import digest

    workflow, _, provider = setup
    root = workflow.root
    Image.new("RGB", (1024, 1024), "green").save(root / "references/images_1/2.png")
    m = freeze(root, RunOptions())
    m["options"]["image_model"] = "gpt-image-2.5-flare"
    if reverse:
        m["jobs"][:2] = reversed(m["jobs"][:2])
    assert m["jobs"][0]["sha256"] != m["jobs"][1]["sha256"]
    m["jobs"][2]["delta"].update(texts=[], scene="fixture")
    m.pop("thread_id")
    t = m["thread_id"] = digest(m)
    keys = await v1_keys(workflow, m)
    j = workflow.journal
    j.put("manifest", t, m)
    for i in range(3):
        op = "a" * 64 if same_key and i < 2 else keys[i]
        j.put("run_job", f"{t}:{i}", {"key": op})
        j.put(
            "image",
            op,
            {
                "status": "pending" if i < 2 else "downloaded",
                "attempts": 1,
                "task_id": "shared" if i < 2 else "independent",
            },
        )
    before = {k: r for k, r in j.records("image") if r["task_id"] == "shared"}
    calls = []

    async def query(task):
        calls.append(task)
        return {"task_id": task, "status": "SUCCESS", "data": {"data": [{}]}}

    async def download(item, path):
        calls.append("download")
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1024, 1024)).save(path, format="PNG")

    provider.query = query
    provider.download = download
    await download({}, root / f".replicator/raw/{keys[2]}.image")
    calls.clear()
    snapshots = []
    for _ in range(2):
        result = await Workflow(workflow.settings, j, provider).execute(m)
        assert len(result["artifacts"]) == 1 and result["status"] == "partial"
        snapshots.append((root / result["artifacts"][0]).read_bytes())
        assert not calls and not provider.submissions and not provider.analysis
        rows = Service(workflow.settings).status(t)["jobs"]
        assert all(
            r["error_code"] == "legacy_receipt_conflict" and not r["artifact"] for r in rows[:2]
        )
        assert all(j.get("image", k) == r for k, r in before.items())
        assert j.get("manifest", t) == m and not list((root / "artifacts").glob("*shared*"))
    assert snapshots[0] == snapshots[1]


async def v1_keys(w, m):
    from image_replicator.models import GraphState

    state = GraphState(m["thread_id"], m)
    state.prepared = (await w.prepare_images(state))["prepared"]
    state.text_descriptions = [{"image_id": j["image_id"], "texts": []} for j in m["jobs"]]
    state.visual_descriptions = [{"image_id": j["image_id"], "scene": "fixture"} for j in m["jobs"]]
    state.prompts = (await w.compose(state))["prompts"]
    return [w.operation_key(state, i) for i in range(len(m["jobs"]))]


@pytest.mark.parametrize(
    "case",
    [
        "swap",
        "normal",
        "cross_key",
        "cross_task",
        "reuse",
        "no_proof",
        "cache",
        "cache_swap",
        "history",
        "task_only",
        "history_swap",
        "stage10_missing",
        "stage10_empty",
        "stage10_cross",
        "stage10_orphan",
        "stage10_key",
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
async def test_v1_operation_proof(setup, case, reverse):
    import copy

    from image_replicator.storage import digest

    w, _, p = setup
    j = w.journal
    Image.new("RGB", (1024, 1024), "green").save(w.root / "references/images_1/2.png")
    m = freeze(w.root, RunOptions())
    m["jobs"] = m["jobs"][:2]
    if reverse:
        m["jobs"].reverse()
    m["options"]["image_model"] = "gpt-image-2.5-flare"
    for job in m["jobs"]:
        if not case.startswith("cache"):
            job["delta"].update(texts=[], scene="fixture")
    if case.startswith("cache"):
        for field, value in [("texts", []), ("scene", "fixture")]:
            j.put(
                "llm",
                field,
                {
                    "attempts": 1,
                    "result": [{"image_id": job["image_id"], field: value} for job in m["jobs"]],
                },
            )

    def save(m):
        m.pop("thread_id")
        t = m["thread_id"] = digest(m)
        j.put("manifest", t, m)
        return t

    t = save(m)
    ops = await v1_keys(w, m)
    if case == "no_proof":
        ops = ["c" * 64, "d" * 64]
    for i, op in enumerate(ops):
        if case in ("history", "task_only", "history_swap"):
            j.put(
                "job_result",
                f"{t}:{i}",
                dict(generation_status="blocked", operation=op, task_id=f"task{i}"),
            )
        n = 1 - i if case == "task_only" else i
        j.put("image", op, {"attempts": 1, "status": "pending", "task_id": f"task{n}"})
        j.put("run_job", f"{t}:{1 - i if case.endswith('swap') else i}", {"key": op})
    if case.startswith("stage10"):
        with j.connect() as db:
            db.execute("DELETE FROM records WHERE kind='run_job' AND key=?", (t + ":0",))
        if case == "stage10_empty":
            j.put("run_job", t + ":0", {})
        owner = t
        if case == "stage10_orphan":
            owner = "a" * 64
        if case == "stage10_cross":
            other = copy.deepcopy(m)
            other["options"]["concurrency"] = 7
            owner = save(other)
        evidence = dict(
            generation_status="blocked",
            operation=ops[1] if case == "stage10_key" else ops[0],
            task_id="task0" if case == "stage10_key" else "task1",
        )
        j.put("job_result", owner + ":0", evidence)
    runs = [m]
    if case.startswith("cross") or case == "reuse":
        other = copy.deepcopy(m)
        other["options"]["concurrency"] = 7
        ot = save(other)
        runs.append(other)
        for i, op in enumerate(ops):
            if case == "cross_task":
                op = str(i) * 64
                j.put("image", op, {"attempts": 1, "status": "pending", "task_id": f"task{1 - i}"})
            j.put("run_job", f"{ot}:{1 - i if case == 'cross_key' else i}", {"key": op})
    calls = []

    async def query(task):
        calls.append(task)
        return {"task_id": task, "status": "SUCCESS", "data": {"data": [{"n": int(task[-1])}]}}

    async def download(item, path):
        calls.append("download")
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1024, 1024), (item["n"] * 255, 0, 0)).save(path, format="PNG")

    p.query = query
    p.download = download
    for i, op in enumerate(ops):
        row = j.get("image", op)
        row["status"] = "downloaded"
        j.put("image", op, row)
        await download({"n": i}, w.root / f".replicator/raw/{op}.image")
    calls.clear()
    before = {k: dict(j.records(k)) for k in ["manifest", "run_job", "image"]}
    for run in runs * 2:
        result = await Workflow(w.settings, j, p).execute(run)
        if case in {"normal", "reuse", "cache", "history"}:
            assert not calls
            assert len(result["artifacts"]) == 2
            for i, path in enumerate(result["artifacts"]):
                with Image.open(w.root / path) as im:
                    assert im.getpixel((0, 0))[0] == 255 * i
                import hashlib

                row = j.get("job_result", f"{run['thread_id']}:{i}")
                assert row["task_id"] == f"task{i}"
                assert (
                    row["artifact_sha256"]
                    == hashlib.sha256((w.root / path).read_bytes()).hexdigest()
                )
        else:
            assert not calls and not result["artifacts"] and result["status"] == "blocked"
            assert before["image"] == dict(j.records("image"))
            if case.startswith("stage10"):
                assert j.get("job_result", owner + ":0") == evidence
            if case in ("task_only", "history_swap"):
                for i, op in enumerate(ops):
                    assert j.get("job_result", f"{t}:{i}") == dict(
                        generation_status="blocked", operation=op, task_id=f"task{i}"
                    )
        assert not p.analysis and not p.submissions
        assert all(before[k] == dict(j.records(k)) for k in ["manifest", "run_job"])


@pytest.mark.parametrize("branch", ["dev", "main"])
def test_branch_protection_definition(branch):
    path = Path(__file__).resolve().parents[1] / ".github/rulesets" / f"{branch}.json"
    config = json.loads(path.read_text("utf8"))
    rules = {r["type"]: r.get("parameters") for r in config["rules"]}
    assert not config["bypass_actors"] and "merge_queue" not in rules
    assert rules["pull_request"]["allowed_merge_methods"] == ["merge"]
    assert rules["pull_request"]["required_approving_review_count"] == 0
    assert rules["required_status_checks"]["required_status_checks"] == [
        {"context": "quality", "integration_id": 15368}
    ]
