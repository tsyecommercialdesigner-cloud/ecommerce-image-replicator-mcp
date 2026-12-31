"""CI-03, fixtures never evaluate user commands."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_manual as c  # noqa: E402
import guard_manual_write as guard  # noqa: E402


@pytest.mark.component
@pytest.mark.parametrize("name", ["Write", "Edit", "overwrite", "create", "apply_patch"])
def test_hook(name):
    event = dict(
        tool_name=name,
        tool_input={"file_path": "MANUAL.md"}
        if name != "apply_patch"
        else {"patch": "*** Update File: MANUAL.md\n"},
    )
    assert guard.targets(event)
    event["cwd"] = str(ROOT / "docs")
    assert not guard.targets(event)
    assert not guard.targets({"action": "read", "path": "MANUAL.md"})


@pytest.mark.component
def test_parse_without_execution(tmp_path):
    marker = tmp_path / "side-effect"
    c.parse_shell("powershell", f"Set-Content -LiteralPath '{marker}' -Value x", 1)
    c.parse_shell("bash", "touch danger", 1)
    assert not marker.exists()
    with pytest.raises(ValueError):
        c.parse_shell("powershell", "if (", 1)


@pytest.mark.contract
@pytest.mark.parametrize("bad", ["json", "dir", "cli", "profile", "link", "mode", "version"])
def test_bad_examples(monkeypatch, bad):
    # The standalone manual gate verifies live provenance once, outside these fixtures.
    monkeypatch.setattr(c, "published", lambda *args: None)
    monkeypatch.setattr(c, "parse_shell", lambda *a: None)
    text = (ROOT / "MANUAL.md").read_text("utf8")
    before, after = {
        "json": ('"mcpServers":', '"mcpServers":invalid'),
        "dir": ("--project-root", "--bad-dir"),
        "cli": ("config.toml", "config.ini"),
        "profile": ("transport: stdio", "transport: http"),
        "link": ("docs/guidebook-of-ecommerce-image-replicator-mcp.md", "missing-abc"),
        "mode": ("-Overwrite", "-Unsafe"),
        "version": ("git clone --branch v", "git clone --branch x"),
    }[bad]
    assert before in text
    with pytest.raises(ValueError):
        c.validate(text.replace(before, after), "main")
    c.validate(text, "main")


@pytest.mark.contract
def test_topology(tmp_path):
    def git(*args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=test",
                    "-c",
                    "user.email=a@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                cwd=tmp_path,
                stderr=subprocess.PIPE,
            )
            .decode()
            .strip()
        )

    git("init", "-b", "main")

    def commit(name, content=None):
        (tmp_path / name).write_text(content or name, encoding="utf8")
        git("add", name)
        git("commit", "-m", name)
        return git("rev-parse", "HEAD")

    base = commit("base")
    git("switch", "-c", "dev")
    draft = "# Previous stable manual"
    commit("MANUAL.md", draft)
    git("switch", "main")
    git("merge", "--no-ff", "dev", "-m", "merge")
    sha = git("rev-parse", "HEAD")
    git("tag", "v1", sha)
    git("switch", "dev")
    public = "# Current stable manual"
    backfill = commit("MANUAL.md", public)
    c.provenance("v1", sha, backfill, git)
    git("switch", "main")
    git("merge", "--no-ff", "dev", "-m", "backfill")
    c.provenance("v1", sha, git("rev-parse", "HEAD"), git)
    git("switch", "dev")
    # Later changes do not invalidate the release. CI selects the regular layer for mixed edits.
    c.provenance("v1", sha, commit("MANUAL.md", public + " updated"), git)
    git("tag", "other", base)
    with pytest.raises(ValueError):
        c.provenance("other", sha, backfill, git)
    with pytest.raises(ValueError):
        c.provenance("v1", sha, base, git)
    c.provenance("v1", sha, commit("mixed"), git)
    with pytest.raises(subprocess.CalledProcessError):
        c.provenance("missing", sha, backfill, git)


@pytest.mark.contract
def test_maintenance_examples(monkeypatch):
    # Parameter checks run on syntax-checked text. No example is ever invoked.
    monkeypatch.setattr(c, "published", lambda *args: None)
    monkeypatch.setattr(c, "parse_shell", lambda *a: None)
    text = (ROOT / "MANUAL.md").read_text("utf8")
    for before, after in [
        (
            " -Workspace 'D:\\EcommerceImageReplicator'",
            " -Workspace 'D:\\EcommerceImageReplicator' -NoSuchOption",
        ),
        ("install.ps1'", "missing.ps1'"),
        ("diagnose.ps1'", "install.ps1'"),
        ("uninstall.ps1'", "diagnose.ps1'"),
        ("upgrade.ps1'", "rollback.ps1'"),
        (" -BackupRoot 'D:\\MCP-backups'", ""),
        (" -Record (Read-Host", " -Overwrite -Record (Read-Host"),
    ]:
        assert before in text
        with pytest.raises(ValueError, match="脚本、必填参数"):
            c.validate(text.replace(before, after), "main")


@pytest.mark.contract
def test_six_tasks(monkeypatch):
    monkeypatch.setattr(c, "parse_shell", lambda *args: None)
    text = (ROOT / "MANUAL.md").read_text("utf8")
    # Headings may be combined. Update incoming links to the combined anchor too.
    read = Path.read_text

    def combined(path, *args, **kwargs):
        content = read(path, *args, **kwargs)
        if path.name == "README.md":
            return content.replace("MANUAL.md#下载)", "MANUAL.md#下载与安装)").replace(
                "MANUAL.md#安装)", "MANUAL.md#下载与安装)"
            )
        return content

    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_text", combined)
        c.validate(
            text.replace("## 安装\n", "")
            .replace("## 下载\n", "## 下载与安装\n")
            .replace("(#下载)", "(#下载与安装)")
            .replace("(#安装)", "(#下载与安装)"),
            "dev",
        )
    for bad in ("UPGRADE_OK", "INSTALL_OK", "get_run", "artifacts/", "ROLLBACK_OK", "收费", "匿名"):
        with pytest.raises(ValueError):
            c.validate(text.replace(bad, "missing"), "dev")
    for extra in (
        "\nZHENZHEN_IMAGE_API_KEY=" + "dummy",
        "\nZHENZHEN_GEMINILLM_API_KEY=" + "dummy",
        "\n```json\n{}\n```",
    ):
        with pytest.raises(ValueError):
            c.validate(text + extra, "dev")


@pytest.mark.contract
def test_native_config_merge():
    blocks = c.code_blocks((ROOT / "MANUAL.md").read_text("utf8"))
    for lang, body, _ in blocks:
        if lang not in c.CONFIG_PARSERS:
            continue
        example = c.CONFIG_PARSERS[lang](body)
        original = {"command": "preserve"}
        services = {"other": original}
        for _ in range(2):
            if lang == "yaml":
                config = example[0]["insert"][0]["config"]
                services[config["serverName"]] = config
            else:
                services.update(example["mcp_servers" if lang == "toml" else "mcpServers"])
        assert set(services) == {"other", c.SERVICE} and services["other"] is original
        service = services[c.SERVICE]
        assert service["command"].replace("\\", "/") == c.INSTALL + "/.venv/Scripts/python.exe"
        assert service["args"] == [
            "-I",
            "-B",
            "-m",
            "image_replicator",
            "--project-root",
            c.INSTALL.replace("/", "\\"),
        ]


@pytest.mark.contract
def test_entry(maintenance_tools, tmp_path):
    project = tmp_path / "missing installation"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    upgrade = [
        "-Tag",
        "v0.1.10",
        "-ExpectedCommit",
        "a" * 40,
        "-BackupRoot",
        tmp_path / "backup",
        "-Workspace",
        workspace,
    ]
    rollback = ["-Record", tmp_path / "record.json"]
    for action, args, valid in [
        ("upgrade", upgrade, True),
        ("upgrade", [*upgrade, "-Overwrite"], True),
        ("rollback", rollback, True),
        ("upgrade", [*upgrade, "-NoSuchOption"], False),
        ("rollback", upgrade, False),
        ("upgrade", upgrade[:-2], False),
        ("rollback", [*rollback, "-Overwrite"], False),
    ]:
        cmd = [
            "pwsh",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            maintenance_tools / f"scripts/{action}.ps1",
            "-ProjectDir",
            project,
            *args,
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        assert proc.returncode and not proc.stdout
        result = json.loads(proc.stderr)
        assert result["marker"] == action.upper() + "_FAILED"
        # Valid forms reach environment checks, never the install or a release API.
        expected = "PROJECT_NOT_FOUND" if os.name == "nt" else "MAINTENANCE_FAILED"
        if action == "rollback" and os.name == "nt":
            expected = "RECORD_INVALID"
        assert result["code"] == (expected if valid else "PARAMETER_INVALID")
        assert not project.exists() and not (tmp_path / "backup").exists()


@pytest.mark.contract
@pytest.mark.parametrize("kind", [1, 2])
def test_published_facts(monkeypatch, kind):
    monkeypatch.delenv("BASELINE", raising=False)
    monkeypatch.setattr(c, "provenance", lambda *args: None)
    sha = "d" * 40
    item = {"name": "pkg.whl", "size": 500, "sha256": "a" * 64}
    metadata = dict(
        main=dict(run_id=1, job_id=2), release=dict(run_id=3, job_id=4), packages=[item]
    )
    metadata.update(format=kind, target=sha)
    if kind == 2:
        metadata["candidate"] = metadata.pop("main")
    date = "2026-12-12T11:45:00Z"
    monkeypatch.setattr(c.vr, "official", lambda *args: (metadata, date))
    base = "https://github.com/" + c.vr.REPO
    fields = [
        base + "/releases/tag/v0.1.11",
        base + "/actions/runs/1/job/2",
        base + "/actions/runs/3/job/4",
        date,
        "pkg.whl | 500 | " + item["sha256"],
        sha,
        "Windows Linux Host 本地 CI 业务 安装 回滚",
    ]
    section = " ".join(fields)
    tag = "v0.1.11"
    c.published(section, tag, sha)
    for url in fields[:3]:
        for correct in (
            f"[记录]({url})",
            f'[记录]({url} "CI")',
            f"[记录][ref]\n\n[ref]: {url}\n\n",
        ):
            c.published(section.replace(url, correct), tag, sha)
        for wrong in (
            url + "0",
            f"[{url}]({url}0)",
            f'[{url}]({url}0 "CI")',
            f"[{url}][ref]\n\n[ref]: {url}0\n\n",
            f"[{url}][missing]",
            f"[记录]({url}0)\n\n[unused]: {url}\n\n",
        ):
            with pytest.raises(ValueError):
                c.published(section.replace(url, wrong), tag, sha)
    for field in fields:
        with pytest.raises(ValueError):
            c.published(section.replace(field, "invalid"), tag, sha)

    metadata["target"] = "e" * 40
    with pytest.raises(ValueError):
        c.published(section, tag, sha)
    assert c.vr.verification_jobs({"format": 0}) == ()


@pytest.mark.unit
def test_doc_paths_and_version():
    version = subprocess.check_output(
        ["git", "tag", "--list", "v*", "--sort=-version:refname"], cwd=ROOT, text=True
    ).splitlines()
    assert any(tag in (ROOT / "MANUAL.md").read_text("utf8").splitlines()[0] for tag in version)
    assert "MANUAL.md" in c.release_links((ROOT / "README.md").read_text("utf8"))
    template = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))
    args = template["mcpServers"][c.SERVICE]["args"]
    assert args[-1].replace("\\", "/") == c.INSTALL


@pytest.mark.component
def test_documented_commands_and_template():
    text = (ROOT / "README.md").read_text("utf8")
    assert any(lang == "powershell" for lang, _, _ in c.code_blocks(text))
    c.check_readme(text)
    ref = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))
    for name in ("cherry-studio", "claude-3p", "claude-code"):
        assert ref == json.loads((ROOT / f"docs/hosts/{name}.json").read_text("utf8"))


@pytest.mark.component
def test_legacy_uv_only_for_tagged_templates(monkeypatch):
    monkeypatch.setattr(c, "parse_shell", lambda *args: None)
    revision = "refs/tags/v0.1.14"
    historical = c.material("MANUAL.md", revision)
    assert c.check_examples(historical, revision)
    read = c.material
    monkeypatch.setattr(c, "material", lambda name, rev: read(name, revision))
    with pytest.raises(ValueError, match="启动模板"):
        c.check_examples(historical)


@pytest.mark.component
@pytest.mark.parametrize("lang", ["bash", "powershell", "zsh"])
def test_shell_examples_both_documents(lang):
    good = "echo ok"
    broken = "if (" if lang == "powershell" else "if then"

    def block(body):
        return f"```{lang}\n{body}\n```\n"

    c.check_readme(block(good))
    with pytest.raises(ValueError, match="README.md:1"):
        c.check_readme(block(broken))
    manual = (ROOT / "MANUAL.md").read_text("utf8")
    with pytest.raises(ValueError, match="MANUAL.md:1"):
        c.validate(block(broken) + manual, "dev")


@pytest.fixture
def installed_entry(workspace):
    app = workspace / "中文 安装"
    app.mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(ROOT / name, app / name)
    shutil.copytree(ROOT / "src", app / "src", ignore=shutil.ignore_patterns("__pycache__"))
    env = {
        k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")
    }
    subprocess.run(
        [
            "uv",
            "sync",
            "--offline",
            "--no-python-downloads",
            "--locked",
            "--no-dev",
            "--python",
            sys.executable,
        ],
        cwd=app,
        env=env,
        check=True,
        timeout=120,
    )
    service = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))["mcpServers"][c.SERVICE]
    path = service["command"].replace("\\", "/")
    assert path == c.INSTALL + "/.venv/Scripts/python.exe"
    python = (
        app / path.removeprefix(c.INSTALL + "/") if os.name == "nt" else app / ".venv/bin/python"
    )
    assert service["args"][-1].replace("\\", "/") == c.INSTALL
    return app, python, [*service["args"][:-1], str(app)]


@pytest.mark.integration
async def test_doc_stdio_entry(workspace, installed_entry):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    app, python, args = installed_entry
    expected = tomllib.loads((app / "pyproject.toml").read_text("utf8"))["project"]["version"]
    (workspace / "image_replicator.py").write_text("raise RuntimeError('wrong module')")
    params = StdioServerParameters(
        command=str(python),
        args=args,
        cwd=workspace,
        env={"PATH": "", "PYTHONPATH": str(workspace), "VIRTUAL_ENV": str(workspace)},
    )
    run_id = None
    for _ in range(2):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.discover()
                assert client.server_info.version == expected
                assert len((await client.list_tools()).tools) == 12
                data = await client.read_resource("replicator://input-contract")
                contract = json.loads(data.contents[0].text)
                assert contract["workspace_mode"] == "task"
                assert Path(contract["state_directory"]) == app
                scope = {"workspace": str(workspace)}
                assert not (await client.call_tool("inspect_inputs", scope)).is_error
                bad = await client.call_tool("inspect_inputs", {"workspace": "relative"})
                assert bad.is_error
                if not run_id:
                    run = await client.call_tool("prepare_run", scope)
                    assert not run.is_error
                    run_id = run.structured_content["run_id"]
                status = await client.call_tool("get_run", {"run_id": run_id})
                assert not status.is_error and status.structured_content["run_id"] == run_id
    python.unlink()
    with pytest.raises(FileNotFoundError):
        async with stdio_client(params):
            pytest.fail("missing entry unexpectedly started")


@pytest.mark.component
def test_default_manual_readonly(tmp_path):
    docs = [ROOT / name for name in ("MANUAL.md", "README.md")]
    before = [p.read_bytes() for p in docs]
    subprocess.run([sys.executable, c.__file__, "--level", "dev"], cwd=tmp_path, check=True)
    assert [p.read_bytes() for p in docs] == before


@pytest.fixture
def local_manual(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "parse_shell", lambda *args: None)
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    text = (ROOT / "MANUAL.md").read_text("utf8")
    tag = text.splitlines()[0].split(" · ")[1]
    # A local copy follows its own immutable Host examples, even as the root evolves.
    for lang, name in (
        ("toml", "codex.toml"),
        ("json", "claude-code.json"),
        ("yaml", "dsh.cordis.patch.yml"),
    ):
        path = "docs/hosts/" + name
        block = next(body for kind, body, _ in c.code_blocks(text) if kind == lang)
        text = text.replace(block, c.material(path, "refs/tags/" + tag).replace("\r\n", "\n"))
    path = tmp_path / ".local/manuals" / tag / "MANUAL.md"
    path.parent.mkdir(parents=True)
    (tmp_path / "MANUAL.md").write_text(text, encoding="utf8")
    git_dir = subprocess.check_output(
        ["git", "rev-parse", "--absolute-git-dir"], cwd=ROOT, text=True
    )
    monkeypatch.setenv("GIT_DIR", git_dir.strip())
    path.write_text(
        text.replace("Windows 成员", "本地实施 Windows 成员").replace(
            "](docs/", "](https://example.invalid/docs/"
        ),
        encoding="utf8",
    )
    return path


@pytest.mark.component
def test_local_path(local_manual, capsys):
    path = local_manual
    for target in (path, path.relative_to(c.ROOT)):
        c.main(["--offline", "--manual", str(target)])
        assert str(path.relative_to(c.ROOT)) in capsys.readouterr().out
    for wrong in (path.parent / "other.md", path.with_name("missing"), c.ROOT / "other/MANUAL.md"):
        with pytest.raises(SystemExit, match="目标路径"):
            c.main(["--manual", str(wrong)])
    path.unlink()
    with pytest.raises(SystemExit, match="文件缺失"):
        c.main(["--manual", str(path)])


@pytest.mark.contract
def test_local_version_links(local_manual):
    path = local_manual
    text = path.read_text("utf8")
    (path.parent / "guide.md").write_text("# Good Link", encoding="utf8")
    for bad in (
        text.replace("本地实施", ""),
        text.replace("成员", ""),
        text.replace(path.parent.name, "v9.8.7", 1),
        text + "\n[指南](missing.md)",
        text + "\n[指南](guide.md#wrong)",
        text.replace("D:\\MCP-tools", "Z:\\other"),
    ):
        with pytest.raises(ValueError):
            c.validate(bad, "dev", document=path, offline=True)
    c.validate(text + "\n[指南](guide.md#good-link)", "dev", document=path, offline=True)


@pytest.mark.contract
def test_offline_boundary(monkeypatch, capsys):
    monkeypatch.setattr(c, "parse_shell", lambda *a: None)

    def unavailable(*args):
        raise OSError("offline")

    monkeypatch.setattr(c.vr, "official", unavailable)
    c.main(["--offline"])
    assert "尚未在线核实" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        c.main(["--offline", "--level", "release"])
    with pytest.raises(SystemExit, match="正式证据"):
        c.main([])


@pytest.mark.contract
def test_candidate_separate_from_current(monkeypatch):
    monkeypatch.setattr(c, "parse_shell", lambda *args: None)
    text = (ROOT / "MANUAL.md").read_text("utf8")
    candidate = text + "\n候选 v9.9.9 未发布，不替换正式入口。\n"
    c.validate(candidate, "dev")
    with pytest.raises(ValueError, match="正式标签指向"):
        sha = candidate.split("$ExpectedCommit = '")[1][:40]
        c.validate(candidate.replace(sha, "0" * 40), "dev")


@pytest.mark.component
def test_project_reminders(tmp_path, monkeypatch):
    from hooks import guard_manual_write as manual
    from hooks import guard_skill_write as skill

    for module in (manual, skill):
        monkeypatch.setattr(module, "ROOT", tmp_path)
    phase = "PostToolUse"
    local = ".local/manuals/v1.2.3/MANUAL.md"
    patch = "\n".join(
        "*** " + x
        for x in [
            "Update File: MANUAL.md",
            "Move to: " + local,
            "Update File: " + local,
            "Update File: a/SKILL.md",
            "Move to: b/SKILL.md",
            "Delete File: c/SKILL.md",
            "Update File: unrelated.md",
        ]
    )
    args = {"patch": patch}
    message = manual.reminder(phase, tmp_path, manual.targets("apply_patch", args))
    assert message.count("v1.2.3") == 1 and "根手册" in message and "不重建" in message
    assert "unrelated" not in message
    assert manual.reminder(phase, tmp_path, ["docs/MANUAL.md"]) is None
    message, failed = skill.feedback(phase, tmp_path, skill.targets("apply_patch", args))
    assert failed and "不自动重建" in message
    assert all(str(Path(x) / "SKILL.md") in message for x in "abc")
    assert not list(tmp_path.iterdir())
    for name in ("Write", "Edit", "MultiEdit"):
        assert manual.targets(name, {"file_path": local}) == [local]
    for tool in ("write_file", "edit_file"):
        for module, path, spec in [
            (manual, local, "manual-writing"),
            (skill, "a/SKILL.md", "skill-writing"),
        ]:
            event = dict(
                hookEventName=phase,
                cwd=str(tmp_path),
                result="ok",
                toolCall=dict(name=tool, args={"Path": path}),
            )
            output = module.agy_hook(event)["overwriteResult"]
            assert (
                output.startswith("ok")
                and spec + "/spec.md" in output
                and spec + "/guide.md" in output
            )
            assert module.agy_hook(dict(event, error="failed")) == {}
            assert module.agy_hook(dict(event, result=None)) == {}


@pytest.mark.contract
def test_shared_instructions_and_routes():
    instructions = (ROOT / "AGENTS.md").read_text("utf8")
    for name in ("CLAUDE.md", "GEMINI.md", "CONVENTIONS.md"):
        assert "AGENTS.md#手册维护" in (ROOT / name).read_text("utf8")
    for token in ("--manual", "--offline", "PostToolUse", "人工复核", "全文复验"):
        assert token in instructions
    rules = (ROOT / "CONVENTIONS.md").read_text("utf8")
    assert "AGENTS.md#engineering-practices" in rules
    assert "openspec/specs/git-collaboration/spec.md" in rules
    assert "发布 PR 完整验收并生成候选产物" not in rules
    for name in (".codex/hooks.json", ".claude/settings.json", ".agents/hooks.json"):
        config = json.loads((ROOT / name).read_text("utf8"))
        for phase in ("PreToolUse", "PostToolUse"):
            routes = next(v[phase] for v in config.values() if isinstance(v, dict) and phase in v)
            commands = [h["command"] for route in routes for h in route["hooks"]]
            for kind in ("skill", "manual"):
                assert sum(f"scripts/hooks/guard_{kind}_write.py" in cmd for cmd in commands) == 1


@pytest.mark.component
def test_tracked_and_packaged_material(tmp_path, monkeypatch):
    import zipfile

    import check_secrets
    import verify_candidate_install as candidate

    workflow = ".github/workflows/ci.yml"
    assert not check_secrets.delivery_content(workflow, b"GH_TOKEN: " + b"${{ github.token }}")
    assert check_secrets.delivery_content(workflow, b"GH_TOKEN: fixture")
    monkeypatch.setattr(check_secrets, "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "MANUAL.md").write_text("ok")
    subprocess.run(["git", "add", "MANUAL.md"], cwd=tmp_path, check=True)
    check_secrets.main()
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"api_key": "fixture"}))
    subprocess.run(["git", "add", "config.json"], cwd=tmp_path, check=True)
    with pytest.raises(SystemExit, match="config.json"):
        check_secrets.main()
    config.write_text(json.dumps({"api_key": ""}))
    subprocess.run(["git", "add", "config.json"], cwd=tmp_path, check=True)
    check_secrets.main()
    note = ".local/manuals/v1.0.0/MANUAL.md"
    (tmp_path / note).parent.mkdir(parents=True)
    (tmp_path / note).write_text("private")
    subprocess.run(["git", "add", "-f", note], cwd=tmp_path, check=True)
    with pytest.raises(SystemExit, match="private path"):
        check_secrets.main()
    for name in (
        note,
        "backups/session.txt",
        "old.bak",
        "private/config.json",
        "docs/config.txt",
        "docs/empty.ini",
        "private/python/module.pyd",
        "private/git/ca.pem",
        "private/git/mixed.pem",
    ):
        with zipfile.ZipFile(tmp_path / "example.zip", "w") as archive:
            data = '{"api_key":"fixture"}' if name.endswith((".json", ".txt")) else "test"
            if name.endswith(".ini"):
                data = "api_key="
            if name.endswith(".pem"):
                data = "-----BEGIN CERTIFICATE-----"
                if name.endswith("mixed.pem"):
                    data += "\n-----BEGIN " + "PRIVATE KEY-----"
            archive.writestr(name, data)
        with zipfile.ZipFile(tmp_path / "example.zip") as archive:
            if name.endswith((".pyd", "/ca.pem", ".ini")):
                candidate.check_windows_contents(archive)
            else:
                with pytest.raises(ValueError):
                    candidate.check_windows_contents(archive)


@pytest.mark.contract
def test_local_handoff(local_manual):
    path = local_manual
    before = (c.ROOT / "MANUAL.md").read_bytes()
    path.write_text(path.read_text("utf8") + "\n保留现场记录\n", encoding="utf8")
    c.main(["--offline", "--manual", str(path)])
    with path.open("a", encoding="utf8") as f:
        f.write("待确认的冲突不覆盖原记录。\n")
    c.main(["--offline", "--manual", str(path)])
    assert "保留现场记录" in path.read_text("utf8")
    assert (c.ROOT / "MANUAL.md").read_bytes() == before
    rules = (ROOT / "AGENTS.md").read_text("utf8")
    for phrase in ("无副本或无权限", "不阻塞", "脱敏", "不自动提交", "冲突保留", "停用相应步骤"):
        assert phrase in rules


@pytest.mark.contract
def test_delivery_instructions():
    text = (ROOT / "MANUAL.md").read_text("utf8")
    for term in (
        "候选 Windows",
        "发布者不符",
        "PreviousPins",
        "非敏感",
        "未决回执",
        "不得重放",
        "来源不明",
        "实际版本",
    ):
        assert term in text
    guide = (ROOT / "docs/CI-CD.md").read_text("utf8")
    for action in ("install", "upgrade", "diagnose", "rollback", "uninstall"):
        start = "& $launcher @verified -Action " + action
        command = start + guide.split(start, 1)[1].split("`", 1)[0]
        assert "`" + command + "`" in text


@pytest.mark.contract
def test_legacy_limit(local_manual):
    old = local_manual.parents[1] / "v0.1.10" / "MANUAL.md"
    old.parent.mkdir()
    old.write_text("# 本地实施 v0.1.10 成员与维护者", encoding="utf8")
    with pytest.raises(SystemExit, match="操作未核实"):
        c.main(["--manual", str(old), "--offline"])


@pytest.mark.contract
def test_package_actions_in_copy(local_manual):
    text = local_manual.read_text("utf8")
    for action in ("install", "upgrade", "diagnose", "rollback", "uninstall"):
        wrong = "uninstall" if action != "uninstall" else "install"
        with pytest.raises(ValueError, match="Windows 包 " + action):
            c.validate(
                text.replace("-Action " + action, "-Action " + wrong), "dev", document=local_manual
            )
    with pytest.raises(ValueError, match="Windows 包 upgrade"):
        c.validate(text.replace(" -BackupRoot $backup", ""), "dev", document=local_manual)
    c.validate(text, "dev", document=local_manual)


@pytest.mark.contract
def test_single_file_manual(monkeypatch):
    tag = "v0.1.15"
    sha = "a" * 40
    monkeypatch.setattr(c.subprocess, "check_output", lambda *a, **kw: sha)
    text = (ROOT / "MANUAL.md").read_text("utf8").replace("v0.1.14", tag)
    text = re.sub(r"\x60{3}powershell.*?\x60{3}", "", text, flags=re.S)
    name = c.vr.installer_name(tag)
    text += f"\n正式提交 {sha}\n\n[{name}](https://github.com/{c.vr.REPO}/releases/download/{tag}/{name})\n"
    c.validate(text, "dev")
    for before, after in [
        ("/download/" + tag, "/download/latest"),
        ("Maintenance.exe", ""),
        (sha, "b" * 40),
    ]:
        with pytest.raises(ValueError):
            c.validate(text.replace(before, after), "dev")
