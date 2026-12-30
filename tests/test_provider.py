import asyncio
import json

import httpx
import pytest

from image_replicator.config import KEYS, Settings
from image_replicator.models import TextBatch, VisualBatch
from image_replicator.provider import (
    LLMHTTPFailure,
    Provider,
    ProviderFailure,
    SafeToRetry,
    SubmissionUnknown,
    gemini_response_schema,
    inline_schema,
)


def provider(tmp_path, handler):
    return Provider(
        Settings(tmp_path, tmp_path, 2, 100_000, 1000, download_hosts=("cdn.example.org",)),
        dict.fromkeys(KEYS, "test-not-a-real-key"),
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


async def test_async_submit_top_level_task_id(tmp_path):
    def handler(request):
        assert request.url.path == "/v1/image/generations"
        assert not request.url.params
        assert json.loads(request.content)["model"] == "zhenzhen-image-g-v2.6-flare"
        return httpx.Response(200, json={"task_id": "known"})

    p = provider(tmp_path, handler)
    assert await p.submit({"model": "zhenzhen-image-g-v2.6-flare"}) == "known"
    await p.close()


@pytest.mark.parametrize("code,body", [(500, {}), (429, {}), (200, {}), (200, {"task_id": ""})])
async def test_ambiguous_http_outcomes_are_not_retried(tmp_path, code, body):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(code, json=body)

    p = provider(tmp_path, handler)
    with pytest.raises(SubmissionUnknown):
        await p.submit({})
    assert len(calls) == 1
    await p.close()


@pytest.mark.parametrize(
    "error,expected",
    [
        (httpx.ConnectError, SafeToRetry),
        (httpx.ReadTimeout, SubmissionUnknown),
        (httpx.WriteError, SubmissionUnknown),
    ],
)
async def test_transport_uncertainty(tmp_path, error, expected):
    def handler(request):
        raise error("test", request=request)

    p = provider(tmp_path, handler)
    with pytest.raises(expected):
        await p.submit({})
    await p.close()


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.example.org/image",
        "https://evil.invalid/image",
        "https://user:password@cdn.example.org/image",
    ],
)
async def test_download_rejects_unauthorized_targets(tmp_path, url):
    def handler(request):
        pytest.fail("Must reject before network access")

    p = provider(tmp_path, handler)
    with pytest.raises(ProviderFailure):
        await p.download({"url": url}, tmp_path / "image")
    await p.close()


@pytest.mark.parametrize("contract", [TextBatch, VisualBatch])
def test_gemini_schema_expands_refs_without_losing_validation(contract):
    from jsonschema import Draft202012Validator

    original = contract.model_json_schema()
    before = json.dumps(original, sort_keys=True)
    expanded = inline_schema(original)
    assert "$ref" not in json.dumps(expanded) and "$defs" not in json.dumps(expanded)
    assert json.dumps(original, sort_keys=True) == before
    if contract is TextBatch:
        valid = {
            "images": [
                {
                    "image_id": "x",
                    "texts": [
                        {
                            "content": "hello",
                            "css": "color:red",
                            "box": {"x": 0, "y": 0, "width": 100, "height": 100},
                        }
                    ],
                }
            ]
        }
        invalid = {
            "images": [
                {
                    "image_id": "x",
                    "texts": [
                        {
                            "content": "hello",
                            "css": "",
                            "box": {"x": 1001, "y": 0, "width": 0, "height": 100},
                        }
                    ],
                }
            ]
        }
    else:
        valid = {"images": [{"image_id": "x", "scene": "A product"}]}
        invalid = {"images": [{"image_id": "x", "scene": "", "unknown": True}]}
    for schema in (original, expanded):
        validator = Draft202012Validator(schema)
        assert validator.is_valid(valid)
        assert not validator.is_valid(invalid)


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "https://external.invalid/schema"},
        {"$ref": "#/$defs/missing"},
        {"$defs": {"loop": {"$ref": "#/$defs/loop"}}, "$ref": "#/$defs/loop"},
        {"$defs": {"x": {"type": "string"}}, "items": {"$ref": "#/$defs/x", "maxLength": 2}},
    ],
)
def test_schema_rejects_unresolvable_or_ambiguous_refs(schema):
    with pytest.raises(ValueError):
        inline_schema(schema)


def test_supplier_schema_subset_keeps_full_local_contract():
    from pydantic import ValidationError

    projected = gemini_response_schema(TextBatch.model_json_schema())
    encoded = json.dumps(projected)
    for unsupported in ("$defs", "$ref", "additionalProperties", "exclusiveMinimum"):
        assert unsupported not in encoded
    box = projected["properties"]["images"]["items"]["properties"]["texts"]["items"]["properties"][
        "box"
    ]
    assert box["properties"]["width"]["minimum"] == 0
    assert "strictly greater" in box["properties"]["width"]["description"]
    for invalid in (
        {"images": [], "unexpected": "must be rejected locally"},
        {
            "images": [
                {
                    "image_id": "x",
                    "texts": [
                        {
                            "content": "x",
                            "css": "",
                            "box": {"x": 0, "y": 0, "width": 0, "height": 10},
                        }
                    ],
                }
            ]
        },
    ):
        with pytest.raises(ValidationError):
            TextBatch.model_validate(invalid)


async def test_llm_http_error_is_redacted_and_not_exposed_in_exception(tmp_path):
    secret = "test-not-a-real-key"
    message = (
        f"Unknown name '$defs'; Bearer {secret}; "
        "https://example.invalid/?token=private data:image/png;base64,AAABBB"
    )

    def handler(request):
        assert request.headers["Accept"] == "application/json"
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": message,
                    "type": "invalid_request",
                    "code": 400,
                    "request": {"private": "DO_NOT_SAVE"},
                    "authorization": secret,
                }
            },
        )

    p = provider(tmp_path, handler)
    with pytest.raises(LLMHTTPFailure) as caught:
        await p.analyze({"model": "zhenzhen/gm-4-hydrogen"})
    await p.close()
    assert caught.value.terminal
    assert "$defs" not in str(caught.value)
    path = tmp_path / f".replicator/errors/{caught.value.diagnostic_id}.json"
    raw = path.read_text()
    for forbidden in (secret, "example.invalid", "AAABBB", "DO_NOT_SAVE", "authorization"):
        assert forbidden not in raw
    saved = json.loads(raw)
    assert saved["http_status"] == 400
    assert "$defs" in saved["error"]["message"]
    assert len(saved["response_sha256"]) == 64


@pytest.mark.parametrize("mode", ["html", "oversized", "echo"])
async def test_llm_diagnostics_omit_private_and_unstructured_bodies(tmp_path, mode):
    private = "Private business brief which must never appear in error logs"

    def handler(request):
        if mode == "html":
            return httpx.Response(502, text=f"<html>{private}</html>")
        return httpx.Response(
            400, json={"error": {"message": private if mode == "echo" else private * 2000}}
        )

    p = provider(tmp_path, handler)
    with pytest.raises(LLMHTTPFailure) as caught:
        await p.analyze({"messages": [{"role": "user", "content": private}]})
    await p.close()
    raw = (tmp_path / f".replicator/errors/{caught.value.diagnostic_id}.json").read_text()
    assert private not in raw
    assert len(raw) < 4096


@pytest.mark.parametrize("kind", ["text", "visual"])
@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.WriteError, asyncio.CancelledError])
async def test_unknown_after_send(workspace, kind, error):
    from image_replicator.analysis import AnalysisFailure, prepare_reference
    from image_replicator.inputs import freeze
    from image_replicator.models import GraphState, RunOptions
    from image_replicator.server import Service
    from image_replicator.workflow import Workflow

    calls = []

    def handler(request):
        if request.url.path == "/v1/files/upload":
            return httpx.Response(200, json={"url": "https://cdn.example.com/a?sig=secret"})
        calls.append(json.loads(request.content)["model"])
        raise error("private raw")

    p = provider(workspace, handler)
    s = Service(p.settings)
    m = freeze(workspace, RunOptions())
    state = GraphState(m["thread_id"], m, [prepare_reference(workspace, j) for j in m["jobs"][:2]])
    try:
        for i in range(2):
            with pytest.raises(
                asyncio.CancelledError
                if not i and error == asyncio.CancelledError
                else AnalysisFailure
            ):
                await Workflow(p.settings, Service(p.settings).journal, p).describe(state, kind)
        # Split the original batch after restart and change the output cap.
        state.prepared = state.prepared[1:]
        changed = Settings(workspace, workspace, max_output_tokens=4000)
        with pytest.raises(AnalysisFailure) as blocked:
            await Workflow(changed, Service(changed).journal, p).describe(state, kind)
        records = list(s.journal.records("llm"))
        assert len(records) == 1
        record = records[0][1]
        assert record["attempts"] == 1 and record["in_flight"] and record["attempt_id"]
        assert record["image_ids"] == [j["image_id"] for j in m["jobs"][:2]]
        assert record["attempt_id"] == blocked.value.diagnostic["attempt_id"]
        assert s.journal.get("analysis_pending", record["attempt_id"])["cache_key"] == records[0][0]
        assert calls == ["zhenzhen/gm-4-hydrogen"] and "private raw" not in str(record)
    finally:
        await p.close()


@pytest.mark.parametrize(
    "family", ["zhenzhen-image-g-v2.6-flare", "zhenzhen-image-g-v2.6-sunburst"]
)
@pytest.mark.parametrize(
    "canvas,suffix", [([1024, 960], ""), ([1280, 768], "-2k"), ([3840, 2160], "-4k")]
)
async def test_gpt_wire_tiers_no_repost(workspace, family, canvas, suffix):
    from image_replicator.analysis import prepare_reference
    from image_replicator.inputs import freeze
    from image_replicator.models import GraphState, RunOptions
    from image_replicator.server import Service
    from image_replicator.workflow import Workflow

    calls = []

    def handler(request):
        if request.url.path == "/v1/files/upload":
            return httpx.Response(200, json={"url": "https://cdn.example.com/a?sig=secret"})
        calls.append(json.loads(request.content))
        return httpx.Response(503)

    p = provider(workspace, handler)
    m = freeze(workspace, RunOptions(image_model=family))
    job = prepare_reference(workspace, m["jobs"][0])
    job["transform"]["canvas"] = canvas
    state = GraphState(m["thread_id"], m, [job], prompts=["test"])
    try:
        for _ in range(2):
            with pytest.raises(SubmissionUnknown):
                await Workflow(p.settings, Service(p.settings).journal, p).generate_one(state, 0)
        assert len(calls) == 1
        assert set(calls[0]) == {
            "model",
            "prompt",
            "images",
            "size",
            "output_format",
            "n",
            "resolution",
        }
        assert calls[0]["output_format"] == "png" and calls[0]["n"] == 1
        assert calls[0]["model"] == family
        assert calls[0]["resolution"] == (suffix.lstrip("-") or "1k")
        assert calls[0]["images"][0].endswith("?sig=secret")
        assert calls[0]["size"] == "x".join(map(str, canvas))
        assert list(Service(p.settings).journal.records("image"))[0][1]["model"] == family
    finally:
        await p.close()


@pytest.mark.parametrize("kind", ["text", "visual"])
async def test_sparse_intent_never_reaches_transport(workspace, kind):
    from test_analysis_recovery import old_lineage, seed_analysis

    from image_replicator.analysis import UnverifiedHistory, prepare_reference
    from image_replicator.models import GraphState
    from image_replicator.server import Service
    from image_replicator.workflow import Workflow

    old = Service(Settings(workspace, workspace, max_output_tokens=1234))
    _, child = old_lineage(old)
    seed_analysis(
        old,
        child,
        kind,
        {"attempts": 1, "model": "gemini-3.8-flash"}
        if kind == "text"
        else dict(
            attempts=6,
            image_ids=[child["jobs"][0]["image_id"]],
            analysis_kind=kind,
            failure_history=[dict(attempt=6, http_status=503)],
        ),
    )
    calls = []
    p = provider(workspace, lambda req: calls.append(req))
    try:
        state = GraphState(
            child["thread_id"], child, [prepare_reference(workspace, child["jobs"][0])]
        )
        with pytest.raises(UnverifiedHistory):
            await Workflow(Settings(workspace, workspace), old.journal, p).describe_text(state)
        assert calls == []
    finally:
        await p.close()


async def test_upload_order_reuse_and_expiry(tmp_path, monkeypatch):
    from image_replicator import provider as api

    uploads = []
    clock = [5]
    monkeypatch.setattr(api, "monotonic", lambda: clock[0])

    def handler(request):
        assert request.url.path == "/v1/files/upload" and b'name="file"' in request.content
        uploads.append(request.content)
        return httpx.Response(
            200, json={"url": f"https://cdn.example/{len(uploads)}?sig=private", "expires_in": 100}
        )

    p = provider(tmp_path, handler)
    a, b = ["data:image/png;base64," + x for x in ("YQ==", "Yg==")]
    body = {"images": [a, b, a]}
    urls = (await p.prepare_request(body))["images"]
    assert urls == [
        "https://cdn.example/1?sig=private",
        "https://cdn.example/2?sig=private",
        "https://cdn.example/1?sig=private",
    ]
    assert (await p.prepare_request(body))["images"] == urls and body["images"][0] == a
    clock[0] += 101
    assert (await p.prepare_request(body))["images"] != urls and len(uploads) == 4
    await p.close()


@pytest.mark.parametrize("code,payload", [(429, {}), (200, {"url": "bad?sig=private"}), (200, {})])
async def test_upload_failure_stops_before_submit(tmp_path, code, payload):
    def handler(request):
        assert request.url.path == "/v1/files/upload"
        return httpx.Response(code, json=payload)

    p = provider(tmp_path, handler)
    with pytest.raises(ProviderFailure) as err:
        await p.submit({"images": ["data:image/png;base64,YQ=="]})
    assert "private" not in str(err.value)
    await p.close()


@pytest.mark.parametrize(
    "code,data,header,expected",
    [
        (504, {}, "a", "a"),
        (200, {"id": "b"}, None, "b"),
        (200, {"task_id": "c"}, "d", None),
        (200, {"task_id": "c", "id": "b"}, None, None),
    ],
)
async def test_seedance_receipts(tmp_path, code, data, header, expected):
    p = provider(
        tmp_path,
        lambda r: httpx.Response(code, json=data, headers={"X-Task-Id": header} if header else {}),
    )
    if expected:
        assert await p.submit({}) == expected
    else:
        with pytest.raises(SubmissionUnknown):
            await p.submit({})
    await p.close()


@pytest.mark.parametrize(
    "status", ["completed", "SUCCESS", "failed", "FAILURE", "SUBMITTED", "NOT_START", "IN_PROGRESS"]
)
async def test_seedance_polling(tmp_path, status):
    def handler(request):
        assert request.url.path == "/v1/image/generations/task"
        data = {
            "status": status,
            "id": "task",
            "data": {"content": {"image_url": "https://cdn.example/a?sig=ok"}},
        }
        return httpx.Response(200, json={"data": data})

    p = provider(tmp_path, handler)
    result = await p.query("task")
    assert result["status"] == {"completed": "SUCCESS", "failed": "FAILURE"}.get(status, status)
    if result["status"] == "SUCCESS":
        assert result["data"]["data"][0]["url"].endswith("?sig=ok")
    await p.close()


@pytest.mark.parametrize(
    "family,limit,count",
    [
        ("zhenzhen-image-nb-3", 10000, 14),
        ("zhenzhen-image-nb-3-lowprice", 5000, 14),
        ("zhenzhen-image-g-v2.6-flare", 32000, 16),
        ("zhenzhen-image-g-v2.6-sunburst", 32000, 16),
        ("zhenzhen-image-g-v2.6-lowprice", 32000, 16),
    ],
)
async def test_model_limits_before_upload(workspace, family, limit, count):
    from image_replicator.analysis import prepare_reference
    from image_replicator.inputs import freeze
    from image_replicator.models import GraphState, RunOptions
    from image_replicator.server import Service
    from image_replicator.workflow import Workflow

    p = provider(workspace, lambda _: pytest.fail("unexpected request"))
    for i in (0, 1):
        m = freeze(workspace, RunOptions(image_model=family, concurrency=i + 1))
        job = prepare_reference(workspace, m["jobs"][i])
        job["generation_paths"] = [job["prepared_path"]] * (count + i)
        m["jobs"] = [m["jobs"][i]]
        state = GraphState(m["thread_id"], m, [job], prompts=["x" * (limit + 1 - i)])
        with pytest.raises(ProviderFailure, match=str(limit)):
            await Workflow(p.settings, Service(p.settings).journal, p).generate_one(state, 0)
    await p.close()


async def test_upload_size_preflight_and_query_identity(tmp_path):
    import base64

    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, json={"data": {"task_id": "other", "status": "failed"}})

    p = provider(tmp_path, handler)
    with pytest.raises(ProviderFailure, match="10 MB"):
        await p.prepare_request(
            {
                "model": "zhenzhen-image-nb-3-lowprice",
                "images": [
                    "data:image/png;base64,YQ==",
                    "data:image/png;base64,"
                    + base64.b64encode(bytes(10 * 1024 * 1024 + 1)).decode(),
                ],
            }
        )
    with pytest.raises(ProviderFailure):
        await p.query("mine")
    await p.close()


async def test_signed_result_is_refetched_without_repost(workspace, monkeypatch):
    import socket

    from image_replicator.analysis import prepare_reference
    from image_replicator.inputs import freeze
    from image_replicator.models import GraphState, RunOptions
    from image_replicator.server import Service
    from image_replicator.workflow import Workflow

    calls = []

    async def no_delay(_):
        pass

    monkeypatch.setattr("image_replicator.workflow.asyncio.sleep", no_delay)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args: [(None, None, None, None, ("8.8.8.8", 443))]
    )

    def handler(request):
        path = request.url.path
        calls.append(path)
        if request.url.host == "cdn.example.org":
            assert "Authorization" not in request.headers
            return httpx.Response(
                403 if request.url.query == b"sig=expired" else 200, content=b"ok"
            )
        if path == "/v1/files/upload":
            return httpx.Response(200, json={"url": "https://cdn.example/a?sig=private"})
        if path == "/v1/image/generations":
            return httpx.Response(504, headers={"X-Task-Id": "receipt"})
        assert path == "/v1/image/generations/receipt"
        token = ["expired", "fresh"][calls.count(path) - 1]
        return httpx.Response(
            200,
            json={
                "data": {
                    "status": "SUCCESS",
                    "result_url": f"https://cdn.example.org/result?sig={token}",
                }
            },
        )

    p = provider(workspace, handler)
    m = freeze(workspace, RunOptions())
    state = GraphState(
        m["thread_id"], m, [prepare_reference(workspace, m["jobs"][0])], prompts=["test"]
    )
    j = Service(p.settings).journal
    with pytest.raises(ProviderFailure, match="Download"):
        await Workflow(p.settings, j, p).generate_one(state, 0)
    assert "sig=" not in str(list(j.records("image")))
    original_query = p.query

    async def stale(_):
        return {"status": "FAILURE"}

    p.query = stale
    with pytest.raises(ProviderFailure, match="Conflicting"):
        await Workflow(p.settings, j, p).generate_one(state, 0)
    p.query = original_query
    resumed = await Workflow(p.settings, Service(p.settings).journal, p).generate_one(state, 0)
    assert resumed["task_id"] == "receipt"
    assert calls.count("/v1/image/generations") == 1
    await p.close()


async def test_missing_result_and_redacted_failure(tmp_path):
    def handler(request):
        if request.url.path.endswith("/failed"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "status": "failed",
                        "fail_reason": "rate limit https://example.org/x?sig=hidden",
                    }
                },
            )
        return httpx.Response(200, json={"data": {"status": "SUCCESS"}})

    p = provider(tmp_path, handler)
    assert await p.query("missing") == {"status": "SUCCESS", "task_id": "missing"}
    result = await p.query("failed")
    assert "hidden" not in str(result) and "rate limit" in result["fail_reason"]
    await p.close()


async def test_chat_upload_preserves_order_and_signature(tmp_path):
    def handler(request):
        if request.url.path == "/v1/files/upload":
            token = "first" if b"AAA" in request.content else "second"
            return httpx.Response(200, json={"url": "https://cdn.example/a?sig=" + token})
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions" and not body["stream"]
        assert [m["image_url"]["url"].split("=")[-1] for m in body["messages"][0]["content"]] == [
            "first",
            "second",
        ]
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
        )

    p = provider(tmp_path, handler)
    body = {
        "stream": False,
        "messages": [
            {
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + s}}
                    for s in ("QUFB", "QkJC")
                ]
            }
        ],
    }
    assert await p.analyze(body) == "{}"
    assert "sig=" not in str(body)
    await p.close()


@pytest.fixture
def single_job(workspace):
    from image_replicator.inputs import freeze, inspect_images
    from image_replicator.models import RunOptions
    from image_replicator.server import Service

    (workspace / "prompts/images_1.json").write_text(
        json.dumps([{"texts": [], "scene": "x"}] * 3), encoding="utf-8"
    )
    service = Service(Settings(workspace, workspace, poll_seconds=0))
    manifest = freeze(
        workspace, RunOptions(selected_image_ids=[inspect_images(workspace)[0]["image_id"]])
    )
    service.journal.put("manifest", manifest["thread_id"], manifest)
    return service, manifest


@pytest.mark.parametrize("mode", ["reconcile", "poll", "queued"])
async def test_reconciled_success_survives_restart(single_job, monkeypatch, mode):
    from image_replicator.server import Service, create_server
    from image_replicator.storage import atomic_write
    from image_replicator.workflow_v2 import ImageWorkflow

    service, manifest = single_job
    settings = service.settings
    tid = manifest["thread_id"]
    events = []

    def handler(req):
        if req.url.path.endswith("/upload"):
            return httpx.Response(200, json={"url": "https://cdn.example.org/a?sig=input"})
        events.append(req.method)
        if req.method == "POST":
            if mode == "poll":
                return httpx.Response(200, json={"task_id": "original"})
            raise httpx.ReadTimeout("mock")
        assert req.url.path.endswith("/original")
        first = events.count("GET") == 1
        data = {"status": "SUCCESS" if first else "FAILURE"}
        if mode == "queued":
            data["status"] = "IN_PROGRESS" if first else "SUCCESS"
        if mode != "poll":
            data["result_url"] = "https://cdn.example.org/output?sig=temporary"
        return httpx.Response(200, json={"data": data})

    async def download(item, target):
        assert item["url"].endswith("sig=temporary")
        atomic_write(target, (settings.workspace / "references/images_1/1.png").read_bytes())

    def client(*args):
        p = provider(settings.workspace, handler)
        p.download = download
        return p

    monkeypatch.setattr("image_replicator.server.Provider", client)
    monkeypatch.setattr("image_replicator.server.read_keys", lambda *_: {})

    async def execute():
        p = client()
        try:
            return await ImageWorkflow(settings, Service(settings).journal, p).execute(manifest)
        finally:
            await p.close()

    assert not (await execute())["generation_complete"]
    if mode != "poll":
        await create_server(settings).call_tool(
            "reconcile_submission", {"thread_id": tid, "index": 0, "task_id": "original"}
        )
    key = service.journal.get("run_job", tid + ":0")["key"]
    before = service.journal.get("image", key)
    assert "sig=" not in str(before)
    result = await execute()
    assert events == ["POST", "GET", "GET"]
    assert service.journal.get("image", key)["task_id"] == "original"
    assert result["generation_complete"] == (mode == "queued"), service.journal.get(
        "job_result", tid + ":0"
    )
    assert bool(before.get("provider_success")) == (mode != "queued")


async def test_reconcile_rejects_other_local_receipts(single_job, monkeypatch):
    from copy import deepcopy

    from mcp.server.mcpserver.exceptions import ToolError

    from image_replicator.server import create_server
    from image_replicator.storage import digest

    service, manifest = single_job
    j = service.journal
    tid = manifest["thread_id"]
    old = deepcopy(manifest)
    old.pop("thread_id")
    old["options"]["image_model"] = "gpt-image-2.6-flare"
    old["jobs"][0]["source"] = "references/images_1/2.png"
    old["jobs"][0].pop("canvas_model")
    old_tid = old["thread_id"] = digest(old)
    j.put("manifest", old_tid, old)
    j.put("run_job", old_tid + ":0", {"key": "a" * 64})
    j.put(
        "image",
        "a" * 64,
        {
            "status": "pending",
            "task_id": "t8",
            "attempts": 1,
            "model": old["options"]["image_model"],
        },
    )
    j.put("run_job", tid + ":0", {"key": "b" * 64})
    j.put(
        "image",
        "b" * 64,
        {"status": "unknown", "attempts": 1, "model": manifest["options"]["image_model"]},
    )
    j.put(
        "image",
        "c" * 64,
        {
            "status": "downloaded",
            "task_id": "other",
            "attempts": 2,
            "history": [{"task_id": "prior", "result": {"status": "FAILURE"}}],
        },
    )
    artifact = service.settings.workspace / "success.png"
    artifact.write_bytes(b"existing")
    j.put(
        "job_result",
        "other:0",
        {"operation": "c" * 64, "task_id": "saved", "artifact": artifact.name},
    )
    snapshot = {k: dict(j.records(k)) for k in ("run_job", "image", "job_result")}
    queries = []

    def handler(req):
        queries.append(req.url.path)
        return httpx.Response(200, json={"data": {"status": "IN_PROGRESS"}})

    monkeypatch.setattr(
        "image_replicator.server.Provider",
        lambda *args: provider(service.settings.workspace, handler),
    )
    monkeypatch.setattr("image_replicator.server.read_keys", lambda *_: {})
    server = create_server(service.settings)

    async def bind(thread, task):
        return await server.call_tool(
            "reconcile_submission", {"index": 0, "thread_id": thread, "task_id": task}
        )

    with pytest.raises(ToolError):
        await bind(old_tid, "t8")
    for conflict in ("t8", "other", "prior", "saved"):
        with pytest.raises(ToolError):
            await bind(tid, conflict)
    assert not queries and snapshot == {k: dict(j.records(k)) for k in snapshot}
    assert not (await bind(tid, "new")).is_error
    assert queries == ["/v1/image/generations/new"]
    assert j.get("image", "b" * 64)["task_id"] == "new"
    assert j.get("image", "a" * 64) == snapshot["image"]["a" * 64]
    assert artifact.read_bytes() == b"existing"


@pytest.mark.parametrize("case", ["complete", "partial", "missing", "conflict", "body_conflict"])
async def test_partial_receipt_reuses_header(single_job, case):
    from image_replicator.workflow_v2 import ImageWorkflow

    class Partial(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"task_id":"unfinished'
            raise httpx.ReadTimeout("mock body timeout")

    service, manifest = single_job
    calls = []

    def handler(req):
        if req.url.path.endswith("/upload"):
            return httpx.Response(200, json={"url": "https://cdn.example.org/asset"})
        calls.append((req.method, req.url.path))
        if req.method == "GET":
            return httpx.Response(200, json={"data": {"status": "SUCCESS"}})
        headers = [] if case == "missing" else [("X-Task-Id", "known")]
        if case == "conflict":
            headers.append(("X-Task-Id", "other"))
        if case in ("complete", "body_conflict"):
            return httpx.Response(
                504, headers=headers, json={"id": "other"} if case == "body_conflict" else {}
            )
        return httpx.Response(504, headers=headers, stream=Partial())

    p = provider(service.settings.workspace, handler)
    try:
        for _ in range(2):
            await ImageWorkflow(service.settings, service.journal, p).execute(manifest)
    finally:
        await p.close()
    row = service.journal.records("image")[0][1]
    path = "/v1/image/generations"
    assert calls.count(("POST", path)) == 1
    if case in ("complete", "partial"):
        assert calls[1:] == [("GET", path + "/known")] * 2
        assert row["task_id"] == "known" and row["provider_success"]
    else:
        assert len(calls) == 1 and row["status"] == "unknown"


@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("echo", ["plain", "escaped", "unicode", "unicode_scheme", "clean"])
@pytest.mark.parametrize("status", [200, 400])
async def test_upload_echo_never_persisted(single_job, monkeypatch, review, echo, status):
    from image_replicator.storage import atomic_write
    from image_replicator.workflow_v2 import ImageWorkflow

    service, manifest = single_job
    root = service.settings.workspace
    tid = manifest["thread_id"]
    if review:
        manifest["options"]["review_mode"] = "vision"
    else:
        manifest["jobs"][0]["delta"]["scene"] = None
    signature = "only-for-echo-test"
    url = "https://cdn.example.org/x?sig=" + signature
    prompts = []

    async def no_delay(_):
        pass

    monkeypatch.setattr(asyncio, "sleep", no_delay)

    async def download(item, target):
        atomic_write(target, (root / "references/images_1/1.png").read_bytes())

    def handler(req):
        if req.url.path.endswith("/upload"):
            return httpx.Response(200, json={"url": url})
        if req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": {"status": "SUCCESS", "result_url": "https://cdn.example.org/result"}
                },
            )
        body = json.loads(req.content)
        if "prompt" in body:
            prompts.append(body["prompt"])
            return httpx.Response(200, json={"task_id": "generated"})
        parts = body["messages"][1]["content"]
        assert any(part.get("image_url", {}).get("url") == url for part in parts)
        value = "ordinary content" if echo == "clean" else "echo " + url
        if review:
            data = json.loads(parts[0]["text"])
            reply = {
                k: data[k]
                for k in ("image_id", "artifact_sha256", "design_sha256", "reference_sha256")
            }
            reply["checks"] = [
                {"id": c["id"], "verdict": "pass", "evidence": value}
                for c in data["reference_contract"]["checks"]
            ]
        else:
            reply = {"images": [{"image_id": manifest["jobs"][0]["image_id"], "scene": value}]}
        raw = json.dumps(reply)
        if echo == "escaped":
            raw = raw.replace("/", r"\/")
        elif echo == "unicode":
            raw = raw.replace("/", r"\u002f")
        elif echo == "unicode_scheme":
            raw = raw.replace("https://", r"https\u003a\u002f\u002f")
            assert json.loads(raw) == reply
        if status == 400:
            message = "Invalid schema" if echo == "clean" else "Invalid input " + raw
            return httpx.Response(status, json={"error": {"message": message, "code": "bad_input"}})
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": raw}}]}
        )

    p = provider(root, handler)
    p.download = download
    try:
        result = await ImageWorkflow(service.settings, service.journal, p).execute(manifest)
    finally:
        await p.close()
    if status == 400:
        (path,) = (root / ".replicator/errors").glob("*.json")
        diagnostic = json.loads(path.read_text(encoding="utf-8"))
        assert diagnostic["diagnostic_id"] == path.stem and diagnostic["http_status"] == 400
        assert diagnostic["error"]["code"] == "bad_input"
        expected = "Invalid schema" if echo == "clean" else "[REQUEST_CONTENT_OMITTED]"
        assert diagnostic["error"]["message"] == expected
    valid = status == 200 and echo == "clean"
    assert result["generation_complete"] == (review or valid)
    assert len(prompts) == int(review or valid) and signature not in str(prompts)
    if review:
        assert (root / result["artifacts"][0]).is_file()
        assert (
            service.journal.get("job_result", tid + ":0").get("reviewer") == "vision_model"
        ) == valid
    assert signature not in str(service.status(tid))
    for kind in ("llm", "design", "review", "job_result"):
        assert signature not in str(service.journal.records(kind))
    for path in (root / ".replicator").rglob("*.json"):
        assert signature not in path.read_text(encoding="utf-8")
