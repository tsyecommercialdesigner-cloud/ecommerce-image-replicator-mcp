"""Offline probe executed by each released installation, without pytest or real keys."""

import asyncio
import base64
import io
import json
import sys
from importlib.metadata import version
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image

from image_replicator.config import Settings, read_keys
from image_replicator.inputs import freeze
from image_replicator.models import RunOptions
from image_replicator.server import Service
from image_replicator.storage import atomic_write
from image_replicator.workflow_v2 import ImageWorkflow

phase, installation, workspace, evidence, *flags = sys.argv[1:]
assert flags in ([], ["--stable-entry"])
stable = bool(flags)
installation, workspace, evidence = map(Path, (installation, workspace, evidence))
state_file = evidence / "fixture-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {"posts": []}


class Provider:
    async def prepare_request(self, body):
        return body

    async def analyze(self, body):
        raise AssertionError("Fixture supplies analysis; no LLM allowed")

    async def submit(self, body):
        assert phase == "seed", "Upgrade/recovery must not submit again"
        if "images" in body:
            with Image.open(io.BytesIO(base64.b64decode(body["images"][0].split(",")[1]))) as ref:
                state["posts"].append(f"{ref.width}x{ref.height}")
        else:
            state["posts"].append(body["size"])
        return "fixture_" + str(len(state["posts"]))

    async def query(self, task_id):
        if (
            phase == "upgrade"
            and "ZHENZHEN_IMAGE_API_KEY" in read_keys(installation)
            and state.get("legacy")
        ):
            raise AssertionError("T8 id must stay local")
        if phase == "seed" and task_id == "fixture_2":
            raise asyncio.CancelledError  # persist pending receipt at a real graph boundary
        size = state["posts"][int(task_id.split("_")[1]) - 1]
        stream = io.BytesIO()
        Image.new("RGB", tuple(map(int, size.split("x"))), "red").save(stream, format="PNG")
        return {
            "status": "SUCCESS",
            "task_id": task_id,
            "data": {"data": [{"b64_json": base64.b64encode(stream.getvalue()).decode()}]},
        }

    async def download(self, item, target):
        atomic_write(target, base64.b64decode(item["b64_json"]))


async def main():
    keys = read_keys(installation)
    assert set(keys.values()) == {"fixture-not-a-real-key"}
    settings = Settings(installation, workspace, 2, 10_000_000, 8000, poll_seconds=0)
    service = Service(settings)
    if phase == "seed":
        for name in ("references/group", "products", "brief", "prompts"):
            (workspace / name).mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (128, 128), "blue").save(workspace / "references/group/01.png")
        Image.new("RGB", (128, 128), "red").save(workspace / "products/product.png")
        (workspace / "brief/product.md").write_text("Offline fixture", encoding="utf-8")
        (workspace / "prompts/group.json").write_text('[{"texts":[],"scene":"fixture"}]')
        state["legacy"] = "ZHENZHEN_IMAGE_API_KEY" not in keys
        state["threads"] = []
        for concurrency in (1, 2):
            (workspace / "prompts/group.json").write_text(
                json.dumps([{"texts": [], "scene": f"fixture {concurrency}"}])
            )
            manifest = freeze(workspace, RunOptions(concurrency=concurrency))
            service.journal.put("manifest", manifest["thread_id"], manifest)
            state["threads"].append(manifest["thread_id"])
            try:
                await ImageWorkflow(settings, service.journal, Provider()).execute(manifest)
            except asyncio.CancelledError:
                assert concurrency == 2
    else:
        for thread in state["threads"]:
            result = await ImageWorkflow(settings, service.journal, Provider()).execute(
                service.manifest(thread)
            )
            if (
                phase == "upgrade"
                and "ZHENZHEN_IMAGE_API_KEY" in keys
                and service.manifest(thread)["options"]["image_model"].startswith("gpt-image-")
            ):
                # Never forward a pending T8 id to Seedance. Rollback resumes it at T8.
                row = service.status(thread)["jobs"][0]
                if thread == state["threads"][1]:
                    assert row["status"] == "pending" and row["task_id"] == "fixture_2"
                    assert row["recovery_action"] == "inspect_original_t8_receipt"
                else:
                    assert row["artifact"]
            else:
                assert result["generation_complete"]
    assert len(state["posts"]) == 2
    receipts = sorted(record["task_id"] for _, record in service.journal.records("image"))
    assert receipts == ["fixture_1", "fixture_2"]
    args = ["-I", "-B", "-m", "image_replicator", "--project-root", str(installation)]
    if stable:
        # Freeze the registration once. Never execute a command read from a fixture.
        command = installation / ".venv/Scripts/python.exe"
        assert Path(sys.executable) == command
        registration = dict(command=str(command), args=args, cwd=str(evidence))
        if phase == "seed":
            state["entry"] = registration
            state["run_ids"] = {}
        assert registration == state["entry"]
    elif phase != "upgrade":
        args += ["--workspace", str(workspace)]
    params = StdioServerParameters(command=sys.executable, args=args, cwd=str(evidence))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.discover()
            if stable:
                assert client.server_info.version == version("ecommerce-image-replicator-mcp")
            contract = json.loads(
                (await client.read_resource("replicator://input-contract")).contents[0].text
            )
            if stable:
                assert contract["workspace_mode"] == "task"
                assert Path(contract["state_directory"]) == installation
            assert len((await client.list_tools()).tools) == (
                12
                if contract.get("postprocess_recovery_policy") == "downloaded-local-v1"
                else 11
                if contract.get("analysis_recovery_policy") == "explicit-pre-image-child-v1"
                else 8
                if version("ecommerce-image-replicator-mcp") == "0.1.1"
                else 9
            )
            for thread in state["threads"]:
                identity = {"thread_id": thread}
                if (stable and phase == "seed") or (not stable and phase == "upgrade"):
                    imported = await client.call_tool(
                        "import_run", {"workspace": str(workspace), "thread_id": thread}
                    )
                    assert not imported.is_error
                    identity = {"run_id": imported.structured_content["run_id"]}
                    if stable:
                        state["run_ids"][thread] = identity["run_id"]
                if stable:
                    identity = {"run_id": state["run_ids"][thread]}
                status = await client.call_tool("get_run", identity)
                assert not status.is_error
                assert status.structured_content["thread_id"] == thread
                if stable:
                    assert status.structured_content["run_id"] == identity["run_id"]
    state_file.write_text(json.dumps(state), encoding="utf-8")
    print(
        json.dumps(
            {
                "phase": phase,
                "fake_submissions_total": 2,
                "real_provider_requests": 0,
                "legacy_tasks": 2,
                "status": "passed",
            }
        )
    )


asyncio.run(main())
