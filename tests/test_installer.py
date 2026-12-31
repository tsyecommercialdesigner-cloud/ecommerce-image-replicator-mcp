"""Local checks for the member entry. No installer, real credentials or network required."""

import base64
import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.syspath_prepend(str(ROOT / "installer"))
    import bootstrap
    import build_installer

    return bootstrap, build_installer


@pytest.mark.component
@pytest.mark.parametrize(
    "before,after",
    [
        ("level = 3", "level = 1"),
        ("7.1.1", "latest"),
        ("mcp-server", "agent-skills"),
        ("tsyecommercialdesigner-cloud", "other"),
        ("schema_version", "unknown"),
        ("self-contained", "managed"),
        ('"online", "offline"', '"online"'),
    ],
)
def test_config(modules, tmp_path, before, after):
    _, build = modules
    build.configuration()
    path = tmp_path / "invalid.toml"
    text = (build.SOURCE / "installer.toml").read_text("utf8")
    path.write_text(text.replace(before, after), "utf8")
    with pytest.raises((ValueError, ValidationError)):
        build.configuration(path)


@pytest.mark.component
def test_untrusted_build_inputs(modules, tmp_path):
    _, build = modules
    exe = tmp_path / "iscc.exe"
    exe.write_bytes(b"untrusted")
    with pytest.raises(ValueError):
        build.build(exe, exe, exe, tmp_path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.fixture
def example(tmp_path, modules, monkeypatch):
    b, _ = modules
    src = tmp_path / "downloads"
    files = src / "files"
    files.mkdir(parents=True)
    archive = files / (b.PROJECT + "-0.1.14-windows.zip")
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("scripts/maintenance.py", "ok")
    evidence = files / b.EVIDENCE
    evidence.write_bytes(b"evidence")
    pins = dict(
        tag="v0.1.14",
        target="a" * 40,
        evidence_sha256=b.digest(evidence),
        packages=[dict(name=archive.name, sha256=b.digest(archive))],
    )
    (src / "release.json").write_text(json.dumps(pins))
    monkeypatch.setattr(b, "HERE", src)
    args = SimpleNamespace(
        mode="offline", launcher=src / "entry.exe", runtime_archive=src / "runtime.zip"
    )
    args.launcher.write_bytes(b"launcher")
    args.runtime_archive.write_bytes(b"runtime")
    return b, args, pins, tmp_path / "中文 目录"


@pytest.mark.component
def test_persistent_tools(example, monkeypatch):
    b, args, pins, project = example
    monkeypatch.setattr(b, "fetch", lambda *a: pytest.fail("offline"))
    home = b.prepare(args, pins, project)
    args.launcher.unlink()
    args.runtime_archive.unlink()
    args.launcher = home / "Maintenance.exe"
    args.runtime_archive = home / "runtime.zip"
    cache = home / "tools/scripts/__pycache__"
    cache.mkdir()
    (cache / "generated.pyc").touch()
    assert b.existing(args, pins, project) == home
    assert not project.exists()
    tool = home / "tools/scripts/maintenance.py"
    tool.write_bytes(b"changed")
    with pytest.raises(ValueError):
        b.existing(args, pins, project)
    assert tool.read_bytes() == b"changed"


@pytest.mark.component
@pytest.mark.parametrize("name", ["../escape", "C:/x", "foo:secret", "CON", "same", "a."])
def test_invalid_zip(modules, tmp_path, name):
    b, _ = modules
    path = tmp_path / "file.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("SAME", "one")
        z.writestr(name, "two")
    with pytest.raises(ValueError):
        b.tools_from(path, tmp_path / "tools", True)
    assert not (tmp_path / "tools").exists()


@pytest.mark.component
@pytest.mark.parametrize("fault", ["transient", "persistent", "occupied", "other"])
def test_tool_handoff(example, monkeypatch, fault):
    b, args, _, project = example
    target = project.parent / "tools"
    archive = next((args.launcher.parent / "files").glob("*.zip"))
    rename = Path.rename
    sleeps = []
    monkeypatch.setattr(b.time, "sleep", sleeps.append)

    def blocked(path, dest):
        if dest != target or (fault == "transient" and sleeps):
            return rename(path, dest)
        if fault == "occupied":
            dest.mkdir()
            (dest / "keep").write_bytes(b"original")
        exc = PermissionError()
        exc.winerror = 5 if fault != "other" else 32
        raise exc

    monkeypatch.setattr(Path, "rename", blocked)
    if fault == "transient":
        b.tools_from(archive, target, True)
        assert len(sleeps) == 1 and (target / "scripts/maintenance.py").read_bytes() == b"ok"
    else:
        with pytest.raises(PermissionError):
            b.tools_from(archive, target, True)
        assert len(sleeps) == (3 if fault == "persistent" else 0)
        if fault == "occupied":
            assert (target / "keep").read_bytes() == b"original"
        else:
            assert not target.exists()


@pytest.mark.component
def test_modes(example, monkeypatch):
    b, args, pins, project = example
    calls = []

    def fetch(url, target, expected):
        calls.append(url)
        target.write_bytes(b"evidence")
        assert b.digest(target) == expected

    monkeypatch.setattr(b, "fetch", fetch)
    (args.launcher.parent / "files" / b.EVIDENCE).unlink()
    with pytest.raises(ValueError, match="离线"):
        b.prepare(args, pins, project)
    assert not calls and not project.exists()
    args.mode = "online"
    home = b.prepare(args, pins, project)
    assert calls == [f"https://github.com/{b.REPO}/releases/download/v0.1.14/{b.EVIDENCE}"]
    (home / "files" / b.EVIDENCE).write_bytes(b"changed")
    with pytest.raises(ValueError):
        b.prepare(args, pins, project)
    assert len(calls) == 1


@pytest.mark.component
def test_inspect_pending_and_conflict(example):
    b, args, pins, project = example
    home = b.location(project, pins["tag"])
    assert list(b.inspect(project, home, pins)[1]) == ["install"]
    assert not home.exists()
    project.mkdir()
    (project / "notes").touch()
    assert not b.inspect(project, home, pins)[1]
    record = project.parent / "record.json"
    (project.parent / (b.identity(project) + ".lock")).write_text(str(record), "utf8")
    assert list(b.inspect(project, home, pins)[1]) == ["recover"]
    record.write_text("{}")
    with pytest.raises(ValueError):
        b.recovery(record, project, home, pins)
    assert not home.exists()


@pytest.mark.component
@pytest.mark.parametrize(
    "choice,confirm,run",
    [("", "YES", True), ("OVERWRITE", "YES", True), ("OVERWRITE", "no", False), ("", "", False)],
)
def test_menu(example, monkeypatch, choice, confirm, run):
    b, args, pins, project = example
    (project / ".git").mkdir(parents=True)
    (project / "pyproject.toml").write_text(f'[project]\nname="{b.PROJECT}"\nversion="0.1.13"')
    monkeypatch.setenv("LOCALAPPDATA", str(project.parent))
    answers = iter([str(project), "1", str(project.parent), "", "", choice, confirm])
    monkeypatch.setattr("builtins.input", lambda msg: next(answers))
    monkeypatch.setattr(b, "run_core", lambda *a, **kw: kw)
    result = b.choose(args, pins)
    if run:
        assert result["overwrite"] is bool(choice)
    else:
        assert result is None


@pytest.mark.contract
@pytest.mark.parametrize(
    "case",
    [
        "ok",
        "missing",
        "twice",
        "timeout",
        "error",
        "status",
        "action",
        "project",
        "marker",
        "current",
        "version",
        "tool_version",
        "entry",
    ],
)
def test_core_boundary(example, monkeypatch, case):
    b, args, pins, project = example

    def child(cmd, **kw):
        opt = json.loads(base64.b64decode(cmd[-2]))
        assert opt["action"] == "install" and opt["project"] == str(project)
        assert opt["commit"] == pins["target"]
        assert kw["env"]["UV_OFFLINE"] == "1"
        assert cmd[0] == kw["cwd"] / "private/python/python.exe"
        assert cmd[4] == "utf8" and cmd[5] == kw["cwd"] / "scripts/maintenance.py"
        if case == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        data = dict(
            action="install",
            project=str(project),
            marker="INSTALL_OK",
            status="passed",
            stage="完成",
            tool_version=pins["tag"],
            version="0.1.14",
            current=pins["target"],
            entry=str(project / ".venv/Scripts/python.exe"),
        )
        if case in data:
            data[case] = "wrong"
        raw = json.dumps(data)
        return subprocess.CompletedProcess(
            cmd,
            int(case == "error"),
            "" if case == "missing" else raw * 2 if case == "twice" else raw,
        )

    monkeypatch.setattr(b.subprocess, "run", child)
    if case == "ok":
        result = b.run_core(args, pins, project, "install")
        assert result["restart_allowed"] and result["verification"]["host"] == "pending"
    else:
        with pytest.raises((ValueError, KeyError, subprocess.TimeoutExpired)):
            b.run_core(args, pins, project, "install")


@pytest.mark.contract
@pytest.mark.parametrize("action", ["upgrade", "rollback"])
@pytest.mark.parametrize("bad", ["", "backup_id", "target", "tool", "stage", "project", "version"])
def test_recovery_receipt(example, action, bad):
    b, _, pins, project = example
    home = b.location(project, pins["tag"])
    backup = "replicator-" + "1" * 32
    path = home / "backups" / backup / "record.json"
    path.parent.mkdir(parents=True)
    old = "d" * 40
    upgrade = action == "upgrade"
    saved = dict(
        format=4,
        verified=True,
        project=str(project),
        tool=str(home / "tools"),
        target=pins["target"],
        source=old,
        stage="complete",
        backup_id=backup,
        version="0.1.13",
    )
    if bad and bad != "version":
        saved[bad] = "wrong"
    path.write_text(json.dumps(saved))
    if not bad:
        assert b.recovery(path, project, home, pins) == saved
    if not upgrade and bad != "stage":
        saved["stage"] = "rolled_back"
        path.write_text(json.dumps(saved))
    marker = (
        f"UPGRADE_OK {pins['tag']} {pins['target']} {backup}"
        if upgrade
        else (f"ROLLBACK_OK {old} {backup}")
    )
    row = dict(
        status="passed",
        stage="完成",
        action=action,
        project=str(project),
        tool_version=pins["tag"],
        record=str(path),
        target=pins["target"],
        source=old,
        backup_verified=True,
        restart=True,
        last_completed=8,
        backup_id=backup,
        marker=marker,
    )
    if not upgrade:
        row["version"] = "0.1.13"
    if bad == "version":
        row["tool_version"] = "v0.1.12"
    result = subprocess.CompletedProcess([], 0, json.dumps(row))
    options = dict(action=action, project=str(project), record=str(path))
    if bad:
        with pytest.raises(ValueError):
            b.receipt(options, pins, result, home, backup)
    else:
        checked = b.receipt(options, pins, result, home, backup)
        assert checked["backup_id"] == backup and checked["restart_allowed"]


@pytest.mark.component
def test_handled_package_and_bound_instance(example, monkeypatch):
    b, args, pins, project = example
    home = b.prepare(args, pins, project)
    project.mkdir()
    instance = project / ".eir-install.json"
    instance.write_text(
        json.dumps(
            dict(
                version="0.1.13",
                commit="a" * 40,
                source="windows",
                entry=".venv/Scripts/python.exe",
            )
        )
    )
    assert list(b.inspect(project, home, pins)[1]) == ["upgrade", "verify", "uninstall"]
    args.launcher = home / "Maintenance.exe"
    monkeypatch.setenv("LOCALAPPDATA", str(project.parent))
    (home / "instance.txt").write_text(str(project.parent / "other"), "utf8")
    with pytest.raises(ValueError):
        b.choose(args, pins)


@pytest.mark.component
def test_failed_switch_never_advises_restart(example, monkeypatch):
    b, args, pins, project = example
    row = dict(
        action="upgrade",
        project=str(project),
        code="MAINTENANCE_FAILED",
        stage="安装与验收",
        switched=True,
        recovery="rollback.ps1",
    )
    monkeypatch.setattr(
        b.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 1, json.dumps(row))
    )
    result = b.run_core(args, pins, project, "upgrade", empty=True)
    assert result["status"] == "recovery_required" and not result["restart_allowed"]
    assert "回滚" in result["next_action"]


@pytest.mark.component
def test_independent_record_and_recovery(example, monkeypatch):
    b, args, _, project = example
    root = project.parent / "user"
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    embedded = dict(tag="v0.1.15", target="b" * 40, packages=[dict(name="approved")])
    pins = dict(
        **embedded,
        format=3,
        published="verified",
        publication={"run_id": 42},
        installer=dict(
            name=f"{b.PROJECT}-0.1.15-win-x64.exe", size=8, sha256=b.digest(args.launcher)
        ),
    )
    raw = json.dumps(pins)
    (args.launcher.parent / "release.json").write_text(raw)
    with pytest.raises(ValueError, match="独立渠道"):
        b.confirmation(embedded, args.launcher)
    path = root / b.PROJECT / "releases" / embedded["tag"] / "release.json"
    path.parent.mkdir(parents=True)
    path.write_text(raw)
    assert b.confirmation(embedded, args.launcher) == (path, pins)
    for change in [
        dict(target="c" * 40),
        dict(packages=[]),
        dict(published=None),
        dict(publication=None),
    ]:
        path.write_text(json.dumps(pins | change))
        with pytest.raises(ValueError):
            b.confirmation(embedded, args.launcher)
    home = b.location(project, embedded["tag"])
    home.mkdir(parents=True)
    entry = home / "Maintenance.exe"
    entry.write_bytes(args.launcher.read_bytes())
    (home / "release.json").write_text(raw)
    assert b.confirmation(embedded, entry)[1] == pins
    entry.write_bytes(b"different")
    with pytest.raises(ValueError):
        b.confirmation(embedded, entry)


@pytest.mark.component
@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows CNG")
@pytest.mark.parametrize("fault", ["ok", "unavailable", "signature", "commit", "exe", "date"])
def test_signed_online_only(example, monkeypatch, fault):
    import io

    from cryptography.hazmat.primitives.asymmetric import rsa

    b, args, _, project = example
    import verify_release as v

    key = rsa.generate_private_key(65537, 3072)
    tag = "v0.1.16"
    embedded = dict(
        tag=tag, target="b" * 40, packages=[], repository=v.REPO, platform="windows-x86_64"
    )
    info = dict(
        embedded,
        format=3,
        installer=dict(name=v.installer_name(tag), size=8, sha256=b.digest(args.launcher)),
        publication=dict(run_id=3, attempt=1),
        candidate=dict(run_id=1, attempt=1),
        release=dict(run_id=2, attempt=1),
    )
    if fault == "commit":
        info["target"] = "c" * 40
    if fault == "exe":
        info["installer"]["size"] += 1
    (b.HERE / "verification.json").write_text(
        json.dumps(dict(modulus=format(key.public_key().public_numbers().n, "x")))
    )
    date = "isolated candidate" if fault == "date" else "2026-12-31T00:00:00Z"
    raw = v.sealed_record(info, date, {}, key)
    if fault == "signature":
        raw = raw.replace(b"2026-", b"2025-")

    def read(url, timeout):
        assert url == f"https://github.com/{v.REPO}/releases/download/{tag}/release-record.json"
        if fault == "unavailable":
            raise OSError
        response = io.BytesIO(raw)
        response.url = url
        return response

    monkeypatch.setattr(b.urllib.request, "urlopen", read)
    monkeypatch.setenv("LOCALAPPDATA", str(project))
    if fault == "ok":
        path, pins = b.confirmation(embedded, args.launcher, "online")
        assert json.loads(path.read_bytes()) == pins
    else:
        with pytest.raises(ValueError):
            b.confirmation(embedded, args.launcher, "online")
        assert not (b.HERE / "verified.json").exists()
    assert not project.exists()


@pytest.mark.component
def test_workspace_suggestions_and_confirmation(example, monkeypatch):
    import sqlite3

    b, args, pins, project = example
    (project / ".git").mkdir(parents=True)
    (project / "pyproject.toml").write_text(f'[project]\nname="{b.PROJECT}"\nversion="0.1.15"')
    pins["tag"] = "v0.1.16"
    reg = project / ".replicator/task-registry.sqlite"
    reg.parent.mkdir()
    work = project.parent / "工作 区"
    work.mkdir()
    con = sqlite3.connect(reg)
    con.execute("create table records(kind, value)")
    con.executemany(
        "insert into records values ('binding',?)", [(json.dumps({"workspace": str(work)}),)] * 2
    )
    con.commit()
    con.close()
    saved = reg.read_bytes()
    monkeypatch.setenv("LOCALAPPDATA", str(project.parent))
    answers = iter([str(project), "1", str(project.parent), "", "", "", "YES"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(b, "run_core", lambda *a, **kw: kw)
    assert b.choose(args, pins) == dict(
        workspaces=[str(work), str(project.parent)], states=[], overwrite=False
    )
    assert reg.read_bytes() == saved
    reg.write_bytes(b"bad")
    assert b.suggested_workspaces(project) == []


@pytest.mark.component
def test_embedded_origins(example):
    b, _, _, _ = example
    for tag in ("v0.1.14", "v0.1.15"):
        raw = (ROOT / "installer" / f"{tag}.json").read_bytes()
        (b.HERE / f"previous-{tag}.json").write_bytes(raw)
        assert b.previous_record(json.loads(raw)["target"]).read_bytes() == raw
    with pytest.raises(ValueError):
        b.previous_record("c" * 40)


@pytest.mark.component
@pytest.mark.parametrize("status", ["failed", "succeeded"])
def test_setup_only_after_verified_install(example, monkeypatch, status):
    b, args, pins, project = example
    monkeypatch.setenv("LOCALAPPDATA", str(project.parent))
    answers = iter([str(project), "1", "YES"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(b, "run_core", lambda *a: {"status": status})
    seen = []
    monkeypatch.setattr(b, "configure_key", lambda p, first: seen.append((p, first)) or 2)
    assert b.choose(args, pins)["status"] == status
    assert seen == ([(project, True)] if status == "succeeded" else [])


@pytest.mark.component
@pytest.mark.parametrize(
    "outcome", ["ok", "cancel", "unverified", "failed", "old", "wrong-version"]
)
def test_bound_key_menu(example, monkeypatch, outcome):
    b, args, pins, project = example
    home = b.prepare(args, pins, project)
    args.launcher = home / "Maintenance.exe"
    project.mkdir()
    marker = dict(
        version="0.1.13" if outcome == "old" else pins["tag"][1:],
        commit="b" * 40 if outcome == "old" else pins["target"],
        source="windows",
        entry=".venv/Scripts/python.exe",
    )
    (project / ".eir-install.json").write_text(json.dumps(marker))
    monkeypatch.setenv("LOCALAPPDATA", str(project.parent))
    monkeypatch.setattr("builtins.input", lambda _: "3" if outcome != "old" else "4")
    seen = []

    def core(args, pins, path, action):
        assert path == project and action == "verify"
        seen.append(action)
        return dict(
            action=action,
            status="failed" if outcome == "failed" else "succeeded",
            actual_version="0.0.0" if outcome == "wrong-version" else marker["version"],
        )

    def configure(path, first):
        assert path == project and not first
        seen.append("key")
        return {"cancel": 2, "unverified": 3}.get(outcome, 0)

    monkeypatch.setattr(b, "run_core", core)
    monkeypatch.setattr(b, "configure_key", configure)
    if outcome == "unverified":
        with pytest.raises(ValueError, match="重新核对"):
            b.choose(args, pins)
        assert seen == ["verify", "key"]
    elif outcome in {"old", "wrong-version"}:
        with pytest.raises(ValueError):
            b.choose(args, pins)
        assert seen == ([] if outcome == "old" else ["verify"])
    else:
        result = b.choose(args, pins)
        assert seen == (["verify"] if outcome == "failed" else ["verify", "key"])
        assert result["status"] == ("failed" if outcome == "failed" else "succeeded")
        if outcome == "cancel":
            assert "取消" in result["next_action"]


@pytest.mark.component
def test_key_console_interruption_requires_recheck(example, monkeypatch, capsys):
    b, _, _, project = example

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(b.subprocess, "run", interrupt)
    assert b.configure_key(project, first=False) == 3
    output = capsys.readouterr().out
    assert "重新核对" in output and "跳过" not in output and "保持不变" not in output


@pytest.mark.component
def test_key_console_inherits_terminal_without_credentials(example, monkeypatch):
    b, _, _, project = example

    def launch(args, **kwargs):
        assert args == [
            project / ".venv/Scripts/python.exe",
            "-I",
            "-B",
            "-m",
            "image_replicator.key_setup",
            "manage",
        ]
        assert kwargs == {"cwd": project}
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(b.subprocess, "run", launch)
    assert b.configure_key(project, first=False) == 0
