"""Discover installed stdio capabilities without executing provider requests."""

import argparse
import asyncio
import json
import runpy
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

from mcp import types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def expected_version(project: Path, explicit: str | None) -> str:
    """Resolve the target independently of the installed distribution."""
    manifest = project / "pyproject.toml"
    if manifest.is_file():
        info = tomllib.loads(manifest.read_text(encoding="utf8"))["project"]
        if info["name"] != "ecommerce-image-replicator-mcp" or (
            explicit is not None and explicit != info["version"]
        ):
            raise ValueError("Project identity mismatch")
        explicit = info["version"]
    if not explicit:
        raise ValueError("Missing independent target version")
    if version("ecommerce-image-replicator-mcp") != explicit:
        raise RuntimeError("Installed version differs from target")
    return explicit


async def pages(method, field):
    result = []
    page = await method()
    seen = set()
    while True:
        result.extend(getattr(page, field))
        cursor = getattr(page, "next_cursor", None)
        if not cursor:
            return result
        if cursor in seen:
            raise RuntimeError("Repeated discovery cursor")
        seen.add(cursor)
        page = await method(params=types.PaginatedRequestParams(cursor=cursor))


def check_identifiers(tools) -> None:
    """The supported 0.1.7–0.1.12 contracts share both optional identifiers."""
    for tool in tools:
        if tool.name not in {"execute_run", "get_run"}:
            continue
        schema = tool.input_schema
        for field in ("run_id", "thread_id"):
            item = schema["properties"].get(field, {})
            types_ = item.get("type")
            if "anyOf" in item:
                types_ = [option.get("type") for option in item["anyOf"]]
            if (
                field in schema.get("required", [])
                or not isinstance(types_, list)
                or set(types_) != {"string", "null"}
            ):
                raise PROBE["Fault"](f"SCHEMA_{tool.name}_{field}")


async def check(project: Path, workspace: Path | None, target: str) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-I",
            "-B",
            "-m",
            "image_replicator",
            "--project-root",
            str(project),
        ]
        + (["--workspace", str(workspace)] if workspace else []),
        cwd=str(project),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.discover()
            if client.server_info is None or client.server_info.version != target:
                raise RuntimeError("MCP server version differs from target")
            tools = await pages(client.list_tools, "tools")
            expected = {
                "inspect_inputs",
                "import_run",
                "prepare_run",
                "execute_run",
                "get_run",
                "get_design",
                "record_review",
                "prepare_revision",
                "preflight_run",
                "prepare_analysis_recovery",
                "recover_postprocess",
                "reconcile_submission",
            }
            if (
                len(tools) != len(expected)
                or {item.name for item in tools} != expected
                or any(
                    t.input_schema.get("type") != "object"
                    or not isinstance(t.input_schema.get("properties"), dict)
                    or not set(t.input_schema.get("required", []))
                    <= t.input_schema["properties"].keys()
                    for t in tools
                )
            ):
                raise RuntimeError("Installed tool contract mismatch")
            resources = await pages(client.list_resources, "resources")
            prompts = await pages(client.list_prompts, "prompts")
            if [str(i.uri) for i in resources] != ["replicator://input-contract"] or [
                i.name for i in prompts
            ] != ["prepare_inputs"]:
                raise RuntimeError("Installed resource/prompt discovery mismatch")
            contract = await client.read_resource("replicator://input-contract")
            data = json.loads(contract.contents[0].text)
            if target in {
                "0.1.3",
                "0.1.4",
                "0.1.5",
                "0.1.6",
                "0.1.7",
                "0.1.8",
                "0.1.9",
                "0.1.10",
                "0.1.11",
                "0.1.12",
            }:
                if data.get("operational_limit_policy") != "opt-in-v1":
                    raise RuntimeError("Installed operational limit policy mismatch")
                for key in (
                    "batch_images",
                    "request_bytes",
                    "output_tokens",
                    "input_bytes",
                    "input_pixels",
                    "download_bytes",
                    "download_hosts",
                    "poll_timeout",
                    "http_timeout",
                    "default_concurrency",
                    "default_max_visual_revisions",
                ):
                    if data.get(key, "missing") is not None:
                        raise RuntimeError(f"Default limit is not disabled: {key}")
            if data["alignment_policy"] != "reference-creative-v1":
                raise RuntimeError("Installed reference policy mismatch")
            if data["workspace_mode"] != ("fixed" if workspace else "task"):
                raise RuntimeError("Installed workspace mode mismatch")
    check_identifiers(tools)
    print(
        json.dumps(
            {
                "status": "passed",
                "version": target,
                "runtime": "files+png+jpeg+ca+http",
                "tools": 12,
                "resources": 1,
                "prompts": 1,
                "provider_requests": 0,
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--expected-version", help="Trusted release version for isolated installs")
    parser.add_argument("--proxy-mode", choices=["environment", "direct"], default="environment")
    args = parser.parse_args()
    target = expected_version(args.project_root, args.expected_version)
    PROBE["validate_runtime"](args.proxy_mode)
    asyncio.run(
        asyncio.wait_for(
            check(
                args.project_root.resolve(strict=True),
                args.workspace.resolve(strict=True) if args.workspace else None,
                target,
            ),
            timeout=45,
        )
    )


PROBE = runpy.run_path(str(Path(__file__).with_name("runtime_probe.py")))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = str(exc) if isinstance(exc, PROBE["Fault"]) else "PROTOCOL_FAILED"
        print(json.dumps(PROBE["diagnostic"](code)))
        sys.exit(1)
