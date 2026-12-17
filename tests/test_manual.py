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

    def commit(name):
        (tmp_path / name).write_text(name)
        git("add", name)
        git("commit", "-m", name)
        return git("rev-parse", "HEAD")

    base = commit("base")
    git("switch", "-c", "dev")
    commit("feature")
    git("switch", "main")
    git("merge", "--no-ff", "dev", "-m", "merge")
    sha = git("rev-parse", "HEAD")
    git("tag", "v1", sha)
    git("switch", "dev")
    backfill = commit("MANUAL.md")
    c.provenance("v1", sha, backfill, git)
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
def test_published_facts(monkeypatch):
    monkeypatch.setattr(c, "provenance", lambda *args: None)
    sha = "d" * 40
    item = {"name": "pkg.whl", "size": 500, "sha256": "a" * 64}
    metadata = dict(
        main=dict(run_id=1, job_id=2), release=dict(run_id=3, job_id=4), packages=[item]
    )
    date = "2026-12-12T11:45:00Z"
    monkeypatch.setattr(c.vr, "official", lambda *args: (metadata, date))
    base = "https://github.com/" + c.vr.REPO
    fields = [
        base + "/releases/tag/v1",
        base + "/actions/runs/1/job/2",
        base + "/actions/runs/3/job/4",
        date,
        "pkg.whl | 500 | " + item["sha256"],
        sha,
        "Windows Linux Host 本地 CI 业务 安装 回滚",
    ]
    section = " ".join(fields)
    c.published(section, "v1", sha)
    for field in fields:
        with pytest.raises(ValueError):
            c.published(section.replace(field, "invalid"), "v1", sha)
