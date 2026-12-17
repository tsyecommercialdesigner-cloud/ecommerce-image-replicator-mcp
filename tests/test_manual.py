"""CI-03, fixtures never evaluate user commands."""

import json
import os
import subprocess
import sys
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
        "dir": ("--directory", "--bad-dir"),
        "cli": ("codex mcp get", "codex mcp break"),
        "profile": ("transport: stdio", "transport: http"),
        "link": ("docs/hosts/codex.toml", "missing-abc"),
        "mode": (" -Overwrite\n", " -Unsafe\n"),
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
    draft = (
        f"# Manual\n\n> 候选版 v1，待发布\n\n## v1 发行记录\n待确认\n## Usage\ninstall {c.PENDING}"
    )
    commit("MANUAL.md", draft)
    git("switch", "main")
    git("merge", "--no-ff", "dev", "-m", "merge")
    sha = git("rev-parse", "HEAD")
    git("tag", "v1", sha)
    git("switch", "dev")
    public = (
        draft.replace("候选版 v1，待发布", "正式版 v1")
        .replace("待确认", "已核对", 1)
        .replace(c.PENDING, sha)
    )
    backfill = commit("MANUAL.md", public)
    c.provenance("v1", sha, backfill, git)
    git("switch", "main")
    git("merge", "--no-ff", "dev", "-m", "backfill")
    c.provenance("v1", sha, git("rev-parse", "HEAD"), git)
    git("switch", "dev")
    with pytest.raises(ValueError, match="回填"):
        c.provenance("v1", sha, commit("MANUAL.md", public.replace("install", "delete")), git)
    git("tag", "other", base)
    with pytest.raises(ValueError):
        c.provenance("other", sha, backfill, git)
    with pytest.raises(ValueError):
        c.provenance("v1", sha, base, git)
    with pytest.raises(ValueError):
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
    if c.PENDING in text:
        target = "待确认。目标标签"
        assert target in text
        tag = text.split(target, 1)[1].split("、", 1)[0].strip()
        marker = "均须在公开后核对。"
        assert marker in text
        with pytest.raises(ValueError, match="候选声明"):
            c.validate(text.replace(marker, marker + f"{tag} 正式发布成功。", 1), "main")
        for statement in ("已正式发布并验收通过。", "已发布成功。", "正式发布成功。"):
            with pytest.raises(ValueError, match="候选声明"):
                c.validate(text.replace(target, statement + target), "main")
            c.validate(text.replace("## 历史版本", "## 历史版本 " + statement, 1), "main")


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
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
    for name in ("MANUAL.md", "README.md"):
        text = (ROOT / name).read_text("utf8")
        assert "v" + project["version"] in text
    template = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))
    args = template["mcpServers"][c.SERVICE]["args"]
    assert args[-1].replace("\\", "/") == c.INSTALL


@pytest.mark.component
def test_documented_commands_and_template():
    text = (ROOT / "README.md").read_text("utf8")
    assert any(lang == "powershell" for lang, _, _ in c.code_blocks(text))
    c.check_readme(text)
    ref = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))
    assert ref == json.loads((ROOT / "docs/hosts/cherry-studio.json").read_text("utf8"))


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


@pytest.mark.integration
async def test_doc_stdio_entry(workspace):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    args = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))["mcpServers"][c.SERVICE][
        "args"
    ]
    assert args[4:8] == ["python", "-m", "image_replicator", "--project-root"]
    params = StdioServerParameters(
        command=sys.executable, args=[*args[5:8], str(ROOT), "--state-dir", str(workspace)]
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.discover()
            assert not (
                await client.call_tool("inspect_inputs", {"workspace": str(workspace)})
            ).is_error
            assert (await client.call_tool("inspect_inputs", {"workspace": "relative"})).is_error
