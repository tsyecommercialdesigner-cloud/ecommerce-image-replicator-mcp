import json
import shutil
import sys
from importlib.metadata import version
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT = Path(__file__).resolve().parents[1]


async def test_recovery_preflight_failure_is_structured_tool_error_without_payload(workspace):
    from image_replicator.storage import Journal

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(PROJECT),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
        ],
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.discover()
            prepared = (await client.call_tool("prepare_run", {})).structured_content
            thread = prepared["thread_id"]
            Journal(workspace / ".replicator/journal.sqlite").put(
                "job_result", f"{thread}:0", {"generation_status": "blocked"}
            )
            secret = "fixture-copy-payload-not-for-error"
            failed = await client.call_tool(
                "prepare_analysis_recovery",
                {
                    "thread_id": thread,
                    "request_id": "proposed-copy-conflict",
                    "updates": [
                        {
                            "image_id": prepared["jobs"][0]["image_id"],
                            "delta": {
                                "texts": [],
                                "text_replacements": [
                                    {"old": secret, "new": "brand", "source": "fixture"}
                                ],
                            },
                        }
                    ],
                },
            )
            assert failed.is_error
            assert failed.structured_content["status"] == "preflight_failed"
            assert (
                failed.structured_content["preflight"]["jobs"][0]["error_code"]
                == "copy_input_conflict"
            )
            assert secret not in json.dumps(failed.structured_content)
            assert len(Journal(workspace / ".replicator/journal.sqlite").records("manifest")) == 1


async def test_task_workspaces_stdio_restart_and_legacy_import(workspace):
    roots = [workspace / name for name in ("a", "b")]
    for root in roots:
        root.mkdir()
        for name in ("references", "products", "brief", "prompts"):
            shutil.copytree(workspace / name, root / name)
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(PROJECT),
            "--state-dir",
            str(workspace),
            "--allow-workspace-root",
            str(workspace),
            "--proxy-mode",
            "direct",
        ],
        cwd=str(PROJECT),
    )
    runs = []
    for restart in (False, True):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.discover()
                resource = await client.read_resource("replicator://input-contract")
                assert json.loads(resource.contents[0].text)["workspace_mode"] == "task"
                assert json.loads(resource.contents[0].text)["proxy_mode"] == "direct"
                assert (await client.call_tool("prepare_run", {})).is_error
                assert (
                    await client.call_tool("inspect_inputs", {"workspace": str(PROJECT)})
                ).is_error
                if not restart:
                    for root in roots:
                        prepared = await client.call_tool("prepare_run", {"workspace": str(root)})
                        assert not prepared.is_error
                        runs.append(prepared.structured_content)
                    assert runs[0]["run_id"] != runs[1]["run_id"]
                for root, run in zip(roots, runs, strict=True):
                    result = await client.call_tool("get_run", {"run_id": run["run_id"]})
                    assert not result.is_error
                    assert result.structured_content["workspace"].lower() == str(root).lower()
                    assert (
                        await client.call_tool("get_run", {"thread_id": run["thread_id"]})
                    ).is_error
                    imported = await client.call_tool(
                        "import_run", {"workspace": str(root), "thread_id": run["thread_id"]}
                    )
                    assert not imported.is_error
                    assert imported.structured_content["run_id"] == run["run_id"]
                    assert (
                        await client.call_tool("execute_run", {"run_id": "run_missing"})
                    ).is_error
                    # Unknown binding is rejected before any supplier call.


async def test_official_mcp_client_stdio_contracts(workspace):
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(PROJECT),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
        ],
        cwd=str(workspace),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            discovery = await client.discover()
            assert discovery is not None
            assert client.server_info is not None
            assert client.server_info.version == version("ecommerce-image-replicator-mcp")
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "inspect_inputs",
                "import_run",
                "prepare_run",
                "execute_run",
                "get_run",
                "reconcile_submission",
                "get_design",
                "record_review",
                "prepare_revision",
                "preflight_run",
                "prepare_analysis_recovery",
                "recover_postprocess",
            }
            for tool in listed.tools:
                assert tool.input_schema["type"] == "object"
            resources = await client.list_resources()
            assert len(resources.resources) == 1
            resource = await client.read_resource("replicator://input-contract")
            contract = json.loads(resource.contents[0].text)
            image_model = contract["run_options_schema"]["properties"]["image_model"]
            assert (
                contract["run_options_schema"]["properties"]["review_mode"]["default"] == "manual"
            )
            assert (
                contract["analysis_recovery_update_schema"]["properties"]["target_image_model"][
                    "anyOf"
                ][0]["enum"]
                == image_model["enum"]
            )
            assert (
                contract["credential_name"] == "ZHENZHEN_IMAGE_API_KEY"
                and contract["provider"] == "seedance"
            )
            assert image_model["default"] == "zhenzhen-image-nb-3"
            assert image_model["enum"] == [
                "zhenzhen-image-nb-3",
                "zhenzhen-image-g-v2.6-flare",
                "zhenzhen-image-nb-3-lowprice",
                "zhenzhen-image-g-v2.6-sunburst",
                "zhenzhen-image-g-v2.6-lowprice",
            ]
            assert contract["analysis_models"] == {
                "primary": "zhenzhen/gm-4-hydrogen",
                "backup": "zhenzhen/gm-helium",
                "review": "zhenzhen/gm-4-hydrogen",
            }
            assert contract["alignment_policy"] == "reference-creative-v1"
            assert contract["proxy_mode"] == "environment"
            assert contract["no_proxy_compatibility"] == "httpx-bracketed-ipv6-v1"
            assert contract["execution_limit_policy"] == "opt-in-v1"
            assert contract["operational_limit_policy"] == "opt-in-v1"
            assert all(
                contract[k] is None
                for k in (
                    "batch_images",
                    "request_bytes",
                    "output_tokens",
                    "download_hosts",
                    "input_bytes",
                    "download_bytes",
                    "poll_timeout",
                    "http_timeout",
                    "default_concurrency",
                    "default_max_visual_revisions",
                )
            )
            assert set(contract["edit_boundary"]["protected"]) == {
                "composition",
                "objects",
                "relationships",
            }
            definitions = contract["delta_item_schema"]["$defs"]
            assert "BrandStyle" in definitions and "ProductAttribute" in definitions
            assert (
                definitions["DesignOverrides"]["properties"]["objects"]["anyOf"][0]["maxItems"] == 0
            )
            prompts = await client.list_prompts()
            assert len(prompts.prompts) == 1
            result = await client.call_tool("prepare_run", {})
            assert not result.is_error
            thread_id = result.structured_content["thread_id"]
            status = await client.call_tool("get_run", {"thread_id": thread_id})
            assert not status.is_error
            assert len(status.structured_content["jobs"]) == 3
            assert status.structured_content["version"] == 2
            preflight = await client.call_tool("preflight_run", {"thread_id": thread_id})
            assert not preflight.is_error
            assert preflight.structured_content["provider_requests"] == 0
            assert not preflight.structured_content["ready_for_generation"]
            assert contract["analysis_recovery_policy"] == "explicit-pre-image-child-v1"
            rejected_recovery = await client.call_tool(
                "prepare_analysis_recovery",
                {
                    "thread_id": thread_id,
                    "request_id": "unexecuted-is-not-failed",
                    "updates": [
                        {"image_id": status.structured_content["jobs"][0]["image_id"], "delta": {}}
                    ],
                },
            )
            assert rejected_recovery.is_error  # No API key or provider request is required.
            inspection = await client.call_tool("inspect_inputs", {})
            image_id = inspection.structured_content["images"][1]["image_id"]
            selected = await client.call_tool(
                "prepare_run", {"options": {"selected_image_ids": [image_id]}}
            )
            assert not selected.is_error
            assert [job["image_id"] for job in selected.structured_content["jobs"]] == [image_id]
            design = await client.call_tool(
                "get_design", {"thread_id": thread_id, "image_id": image_id}
            )
            assert design.structured_content["missing"] == ["texts", "scene"]
            revision = await client.call_tool(
                "prepare_revision",
                {
                    "parent_thread_id": thread_id,
                    "updates": [{"image_id": image_id, "delta": {"texts": [], "scene": "new"}}],
                },
            )
            assert revision.is_error  # no original completed image
            review = await client.call_tool(
                "record_review",
                {
                    "thread_id": thread_id,
                    "report": {
                        "image_id": image_id,
                        "artifact_sha256": "0" * 64,
                        "design_sha256": "0" * 64,
                        "reference_sha256": "0" * 64,
                        "checks": [],
                    },
                },
            )
            assert review.is_error  # no generated artifact; cannot mark prepared input accepted
            failure = await client.call_tool("execute_run", {"thread_id": "0" * 64})
            assert failure.is_error  # unknown task; no accidental charged call
            invalid = await client.call_tool("get_run", {"thread_id": "../escape"})
            assert invalid.is_error
            (workspace / "prompts/images_1.json").write_text(
                json.dumps([{"design": {"forbidden_elements": ["hands"]}}, {}, {}]),
                encoding="utf-8",
            )
            out_of_scope = await client.call_tool("prepare_run", {})
            assert out_of_scope.is_error


async def test_stdio_offline_recovery_and_migration_after_restart(workspace):
    from test_analysis_recovery import old_lineage, seed_analysis

    from image_replicator.config import Settings
    from image_replicator.inputs import freeze
    from image_replicator.models import RunOptions
    from image_replicator.server import Service

    s = Service(Settings(workspace, workspace, max_output_tokens=1234))
    parent, child = old_lineage(s)
    seed_analysis(
        s,
        child,
        "text",
        {"attempts": 1, "result": [{"image_id": child["jobs"][0]["image_id"], "texts": []}]},
    )
    current = freeze(workspace, RunOptions())
    s.journal.put("manifest", current["thread_id"], current)
    seed_analysis(
        s,
        current,
        "visual",
        {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]},
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(workspace),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
        ],
    )
    params.args.extend(["--max-output-tokens", "1234"])
    ids = {}
    for restart in range(2):
        if restart:
            del params.args[-2:]
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.discover()
            for m in [current, parent]:
                t = m["thread_id"]
                update = {"image_id": m["jobs"][0]["image_id"], "retry_kinds": ["visual"]}
                if m is parent:
                    update["target_image_model"] = "zhenzhen-image-g-v2.6-flare"
                view = await client.call_tool("preflight_run", {"thread_id": t})
                assert view.structured_content["provider_requests"] == 0
                out = await client.call_tool(
                    "prepare_analysis_recovery",
                    {"thread_id": t, "request_id": "offline", "updates": [update]},
                )
                assert not out.is_error, out.content
                value = out.structured_content
                assert value["provider_requests"] == 0 and value["auto_execute"] is False
                if m is parent and not restart:
                    assert (
                        value["preflight"]["jobs"][0]["analysis"]["text"]["status"] == "succeeded"
                    )
                assert ids.setdefault(t, value["thread_id"]) == value["thread_id"]
                origin = child if m is parent else m
                check = await client.call_tool("preflight_run", {"thread_id": origin["thread_id"]})
                run = check.structured_content["jobs"][0]["recovery_run_id"]
                assert run == value["run_id"]
                follow = await client.call_tool("get_run", {"run_id": run})
                assert follow.structured_content["thread_id"] == value["thread_id"]
                assert bool(value.get("idempotent")) == bool(restart)
                if m is parent:
                    dest = await client.call_tool("preflight_run", {"run_id": run})
                    assert (
                        dest.structured_content["jobs"][0]["analysis"]["text"]["status"]
                        == "succeeded"
                    )
                if restart:
                    key = value["thread_id"] + ":0"
                    s.journal.put("run_job", key, {})
                    for tool in ("get_run", "preflight_run"):
                        check = await client.call_tool(tool, {"thread_id": t})
                        rows = check.structured_content["jobs"]
                        assert rows[0]["error_code"] == "missing_image_receipt"
                        assert rows[0]["conflict_thread_id"] == value["thread_id"]
                        assert "recovery_run_id" not in rows[0] and len(rows) == 3
                        assert all(r.get("error_code") != "missing_image_receipt" for r in rows[1:])
                    bad = await client.call_tool(
                        "prepare_analysis_recovery",
                        {"thread_id": t, "request_id": "offline", "updates": [update]},
                    )
                    assert bad.is_error and "missing_image_receipt" in str(bad.content)
                    with s.journal.connect() as db:
                        db.execute("DELETE FROM records WHERE kind='run_job' AND key=?", (key,))
                        db.execute(
                            "DELETE FROM records WHERE kind=? AND key=?",
                            (
                                "migration_link" if m is parent else "analysis_recovery_link",
                                origin["thread_id"] + ":0",
                            ),
                        )
                    for rid in ("offline", "another"):
                        rejected = await client.call_tool(
                            "prepare_analysis_recovery",
                            {"thread_id": t, "request_id": rid, "updates": [update]},
                        )
                        assert rejected.is_error and "broken_recovery_link" in str(rejected.content)
                    broken = await client.call_tool("get_run", {"thread_id": t})
                    rows = broken.structured_content["jobs"]
                    assert len(rows) == 3 and rows[0]["error_code"] == "broken_recovery_link"
                    assert all(r.get("error_code") != "broken_recovery_link" for r in rows[1:])
                    assert len(s.journal.records("analysis_recovery_request")) == 2
    assert not s.journal.records("image") and not s.journal.records("job_result")


async def test_stdio_recovery_barriers(workspace):
    from test_analysis_recovery import seed_analysis

    from image_replicator.config import Settings
    from image_replicator.inputs import freeze
    from image_replicator.models import RunOptions
    from image_replicator.server import Service

    s = Service(Settings(workspace, workspace))
    m = freeze(workspace, RunOptions())
    t = m["thread_id"]
    s.journal.put("manifest", t, m)
    seed_analysis(
        s, m, "text", {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]}
    )
    iid = m["jobs"][0]["image_id"]
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(workspace),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
        ],
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.discover()
        for kind, data, code in [
            ("job_result", {"phase": "preprocess"}, "outside_analysis_recovery"),
            ("run_job", {"key": "lost"}, "missing_image_receipt"),
        ]:
            s.journal.put(kind, t + ":0", data)
            out = await client.call_tool("preflight_run", {"thread_id": t, "image_ids": [iid]})
            assert out.structured_content["jobs"][0]["error_code"] == code
            err = await client.call_tool(
                "prepare_analysis_recovery",
                {
                    "thread_id": t,
                    "updates": [{"image_id": iid, "retry_kinds": ["text"]}],
                    "request_id": "reject",
                },
            )
            assert err.is_error and code in str(err.content)
    assert not s.journal.records("analysis_recovery_request")


async def test_stdio_legacy_pending_across_token_change(workspace):
    from image_replicator.config import Settings
    from image_replicator.inputs import freeze
    from image_replicator.models import RunOptions
    from image_replicator.server import Service

    s = Service(Settings(workspace, workspace))
    m = freeze(workspace, RunOptions())
    t = m["thread_id"]
    iid = m["jobs"][0]["image_id"]
    s.journal.put("manifest", t, m)
    s.journal.put(
        "llm",
        "a" * 64,
        {
            "attempts": 1,
            "analysis_kind": "visual",
            "image_ids": [iid],
            "in_flight": True,
            "attempt_id": "b" * 64,
        },
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(workspace),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
            "--max-output-tokens",
            "4000",
        ],
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.discover()
        out = await client.call_tool("preflight_run", {"thread_id": t})
        jobs = out.structured_content["jobs"]
        assert jobs[0]["analysis"]["visual"]["attempt_id"] == "b" * 64
        assert jobs[0]["recovery_action"] == "verify_analysis_outcome"
        assert jobs[1]["status"] == "analysis_required"
        assert not s.journal.records("image")


def recovery_stdio(workspace):
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "image_replicator",
            "--project-root",
            str(workspace),
            "--workspace",
            str(workspace),
            "--state-dir",
            str(workspace),
        ],
    )


async def test_stdio_sparse_history(workspace):
    from test_analysis_recovery import old_lineage, seed_analysis

    from image_replicator.config import Settings
    from image_replicator.server import Service

    old = Service(Settings(workspace, workspace, max_output_tokens=1234))
    _, child = old_lineage(old)
    t = child["thread_id"]
    iid = child["jobs"][0]["image_id"]
    async with (
        stdio_client(recovery_stdio(workspace)) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.discover()
        for kind, record in [
            ("text", {"attempts": 1, "model": "gemini-3.8-flash"}),
            ("visual", {"attempts": 6, "failure_history": [{"attempt": 6, "http_status": 503}]}),
        ]:
            if kind == "visual":
                record.update(analysis_kind=kind, image_ids=[iid])
            key = seed_analysis(old, child, kind, record)
            out = await client.call_tool("preflight_run", {"thread_id": t})
            assert out.structured_content["jobs"][0]["error_code"] == "unverified_analysis_history"
            refused = await client.call_tool(
                "prepare_analysis_recovery",
                {
                    "thread_id": t,
                    "updates": [
                        {"image_id": iid, "target_image_model": "zhenzhen-image-g-v2.6-flare"}
                    ],
                    "request_id": "blocked",
                },
            )
            assert refused.is_error and "historical" in str(refused.content)
            with old.journal.connect() as conn:
                conn.execute("DELETE FROM records WHERE kind='llm' AND key=?", (key,))
    assert not old.journal.records("migration_link")


async def test_stdio_broken_destinations(workspace):
    from test_analysis_recovery import break_destination, old_lineage

    from image_replicator.config import Settings
    from image_replicator.routing import WorkspaceRouter
    from image_replicator.server import Service

    s = Service(Settings(workspace, workspace))
    parent, _ = old_lineage(s)
    tid = parent["thread_id"]
    async with (
        stdio_client(recovery_stdio(workspace)) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.discover()
        for kind in ("analysis_recovery_link", "migration_link"):
            with s.journal.connect() as conn:
                conn.execute("DELETE FROM records WHERE kind='analysis_recovery_link'")
            for fault in ["forward", "missing", "wrong", "outside", "cycle", "reverse"] + (
                ["source"] if kind == "migration_link" else []
            ):
                break_destination(s, parent, kind, fault)
                if fault == "forward":
                    with s.journal.connect() as db:
                        db.execute("DELETE FROM records WHERE kind=? AND key=?", (kind, tid + ":0"))
                for tool in ("preflight_run", "get_run"):
                    result = await client.call_tool(tool, {"thread_id": tid})
                    assert not result.is_error, result.content
                    rows = result.structured_content["jobs"]
                    assert len(rows) == 3 and rows[0]["error_code"] == "broken_recovery_link"
                    assert "recovery_run_id" not in rows[0] and "recovery_thread_id" not in rows[0]
                    assert rows[1].get("error_code") != "broken_recovery_link"
                reject = await client.call_tool(
                    "prepare_analysis_recovery",
                    {
                        "thread_id": tid,
                        "request_id": "broken",
                        "updates": [
                            {
                                "image_id": parent["jobs"][0]["image_id"],
                                "target_image_model": "zhenzhen-image-g-v2.6-flare",
                            }
                        ],
                    },
                )
                assert reject.is_error and not s.journal.records("analysis_recovery_request")
    assert not s.journal.records("image") and not s.journal.records("llm")
    assert {r["thread_id"] for _, r in WorkspaceRouter(s.settings).registry.records("binding")} == {
        tid
    }
