"""Offline Windows maintenance regressions; all mutations stay in pytest's sandbox."""

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from contextlib import nullcontext
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
windows = pytest.mark.skipif(os.name != "nt", reason="Windows maintenance")


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


m = load("maintenance")
smoke = load("smoke")
candidate = load("verify_candidate_install")


@pytest.mark.integration
def test_zip_check_preserves_smoke_version(tmp_path, monkeypatch):
    monkeypatch.setattr(candidate, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["verify_candidate_install.py", str(tmp_path)])
    monkeypatch.setenv("UV_CACHE_DIR", "")
    monkeypatch.setattr(candidate, "check_archive", lambda *a: None)
    monkeypatch.setattr(candidate, "check_windows_contents", lambda z: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: None)
    files = {"pyproject.toml": b'[project]\nversion="0.1.13"\n', "uv.lock": b"lock"}
    hashes = {name: candidate.vr["digest"](data) for name, data in files.items()}
    monkeypatch.setitem(candidate.vr, "managed", lambda _: hashes)
    with zipfile.ZipFile(tmp_path / candidate.vr["windows_name"]("v0.1.13"), "w") as z:
        for name, data in files.items():
            (tmp_path / name).write_bytes(data)
            z.writestr(name, data)
    for suffix in ("-py3-none-any.whl", ".tar.gz"):
        (tmp_path / ("ecommerce_image_replicator_mcp-0.1.13" + suffix)).write_bytes(b"fixture")
    calls = []
    monkeypatch.setattr(candidate, "call", lambda *a, **kw: calls.append(a))
    candidate.main()
    assert [a[-1] for a in calls if "--expected-version" in a] == ["0.1.13", "0.1.13"]


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "test clone"
    p.mkdir()
    m.git(p, "init", "-q")
    m.git(p, "config", "core.autocrlf", "false")
    (p / "data.md").write_bytes(b"text\n")
    (p / ".gitignore").write_text("ignored\n.venv/\n")
    m.git(p, "add", ".")
    m.git(
        p,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=a@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "seed",
    )
    return p


@pytest.mark.parametrize("kind", ["staged", "worktree", "untracked", "binary", "eol", "ignore"])
def test_git(repo, kind):
    p = repo / "data.md"
    if kind == "eol":
        p.write_bytes(b"text\r\n")
        m.clean(repo)
        assert p.read_bytes() == b"text\r\n"
        return
    if kind == "ignore":
        (repo / "ignored").write_text("local")
        m.git(repo, "add", "-f", "ignored")
        tree = m.git(repo, "write-tree")
        m.git(repo, "rm", "--cached", "ignored")
        with pytest.raises(m.Stop, match="忽略"):
            m.check_switch(repo, tree)
        return
    if kind == "untracked":
        p = repo / "new"
    p.write_bytes(b"a\0b" if kind == "binary" else b"new")
    if kind == "staged":
        m.git(repo, "add", "data.md")
    with pytest.raises(m.Stop):
        m.clean(repo)
    assert p.exists()


def test_origin_tag(repo):
    m.git(repo, "remote", "add", "origin", "https://example.invalid/unknown")
    with pytest.raises(m.Stop):
        m.origin(repo)
    m.git(repo, "tag", "v0.1.8")
    with pytest.raises(m.Stop):
        m.verify_tag(repo, "v0.1.8", "a" * 40)
    assert m.git(repo, "rev-parse", "v0.1.8") == m.git(repo, "rev-parse", "HEAD")


@windows
def test_entry_stops(tmp_path):
    script = ROOT / "scripts/upgrade.ps1"
    p = subprocess.run(
        [
            "pwsh",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            script,
            "-ProjectDir",
            tmp_path / "missing project",
            "-Workspace",
            tmp_path / "workspace",
            "-BackupRoot",
            tmp_path / "backup",
            "-Tag",
            "v0.1.9",
            "-ExpectedCommit",
            "x",
        ],
        capture_output=True,
        timeout=30,
    )
    assert p.returncode and b"passed" not in p.stdout and not (tmp_path / "backup").exists()
    assert b"recovery" in p.stderr


@windows
def test_concurrent(repo):
    with m.exclusive(repo), pytest.raises(m.Stop), m.exclusive(repo):
        pytest.fail("second lock")


@windows
def test_external_module_and_similar_path(repo):
    import _socket
    import shutil

    folder = repo / ".venv"
    folder.mkdir()
    dll = folder / "external.pyd"
    shutil.copyfile(_socket.__file__, dll)
    m.idle(repo)
    # Load by relative name; the host command line contains no installation path.
    code = "import ctypes; dll=ctypes.WinDLL('./external.pyd'); print('ok',flush=True);input()"
    with subprocess.Popen(
        [sys.executable, "-c", code], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            assert child.stdout.readline().strip() == b"ok"
            with pytest.raises(m.Stop):
                m.idle(repo)
            assert child.poll() is None
            other = repo.with_name(repo.name + "2")
            other.mkdir()
            m.idle(other)
        finally:
            child.communicate(b"\n", timeout=10)


def test_workspace_coverage(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(m, "ROOT", tmp_path / "tools")
    b = tmp_path / "backups"
    state = tmp_path / "state"
    registry = state / ".replicator"
    registry.mkdir(parents=True)
    work = tmp_path / "fixed"
    work.mkdir()
    assert m.sources(repo, b, [], [], True) == []
    with pytest.raises(m.Stop):
        m.sources(repo, b, [], [], False)
    with pytest.raises(m.Stop):
        m.sources(repo, b, [str(b)], [], False)
    db = sqlite3.connect(registry / "task-registry.sqlite")
    create_binding(db, work)
    db.commit()
    db.close()
    with pytest.raises(m.Stop):
        m.sources(repo, b, [], [str(state)], True)
    assert set(m.sources(repo, b, [str(work), str(work)], [str(state)], False)) == {work, registry}
    with pytest.raises(m.Stop):
        m.sources(repo, work / "backup", [str(work)], [], False)
    assert not b.exists()


@windows
@pytest.mark.parametrize("kind", ["ok", "acl", "copy", "digest", "wal", "changed", "interrupt"])
def test_backup(tmp_path, monkeypatch, kind):
    folder = tmp_path / "workspace"
    folder.mkdir()
    (folder / "db-wal").write_text("abc")
    (folder / "empty").mkdir()
    run = m.invoke

    def simulate(*args, **kwargs):
        if args[0] == "icacls" and kind == "acl":
            raise m.Stop("acl")
        if args[0] != "robocopy":
            return run(*args, **kwargs)
        assert 1 in kwargs["allowed"] and 8 not in kwargs["allowed"]
        if kind == "copy":
            return run(sys.executable, "-c", "exit(8)", allowed=kwargs["allowed"])
        run(*args, **kwargs)
        p = args[2] / "db-wal"
        if kind == "digest":
            p.write_text("def")
        if kind == "wal":
            p.unlink()
        if kind == "changed":
            (folder / "db-wal").write_text("def")
        if kind == "interrupt":
            raise OSError("partial")

    monkeypatch.setattr(m, "invoke", simulate)
    dest = tmp_path / "backup"
    if kind == "ok":
        path, manifest = m.backup_data(dest, [folder])
        m.validate_backup(path, manifest)
        assert (path / "data-0/empty").is_dir()
    else:
        with pytest.raises((m.Stop, OSError)):
            m.backup_data(dest, [folder])
        assert not list(dest.rglob("record.json"))


def test_expected_version(tmp_path, monkeypatch):
    monkeypatch.setattr(smoke, "version", lambda _: "0.1.7")
    with pytest.raises(ValueError):
        smoke.expected_version(tmp_path, None)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="ecommerce-image-replicator-mcp"\nversion="0.1.8"'
    )
    with pytest.raises(RuntimeError):
        smoke.expected_version(tmp_path, None)
    with pytest.raises(ValueError):
        smoke.expected_version(tmp_path, "0.1.7")


@pytest.mark.parametrize("versions", [[], ["0.1.7"], ["0.1.9", "0.1.9"], ["0.1.9"]])
def test_archive(tmp_path, versions):
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        for i, v in enumerate(versions):
            z.writestr(f"{i}.dist-info/METADATA", f"Name: {m.PACKAGE}\nVersion: {v}\n")
    if versions == ["0.1.9"]:
        candidate.check_archive(wheel, "0.1.9")
    else:
        with pytest.raises(ValueError):
            candidate.check_archive(wheel, "0.1.9")


@windows
def test_exclusive_file(repo):
    import msvcrt

    venv = repo / ".venv"
    venv.mkdir()
    dll = venv / "busy.pyd"
    dll.write_bytes(b"busy")
    with dll.open("r+b") as f:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        with pytest.raises(m.Stop):
            m.idle(repo)
    m.idle(repo)


@windows
def test_link_rejected(tmp_path):
    link = tmp_path / "junction"
    dest = tmp_path / "original"
    dest.mkdir()
    subprocess.run(["cmd.exe", "/c", "mklink", "/J", link, dest], check=True)
    try:
        with pytest.raises(m.Stop):
            m.inventory(tmp_path)
    finally:
        link.rmdir()


@pytest.mark.parametrize("failure", ["sync", "pip", "interpreter"])
def test_validation_stops(tmp_path, monkeypatch, failure, capsys):
    python = tmp_path / ".venv/Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    original = tmp_path / ".venv/Lib/site-packages/example"
    original.mkdir(parents=True)
    broken = original.with_name("example-1.dist-info")
    broken.mkdir()
    monkeypatch.setattr(m, "git", lambda *a: "sha")
    monkeypatch.setattr(m, "project_version", lambda *a: "0.1.9")

    def run(*args, **kwargs):
        if args[0] == "uv":
            if args[1] == failure:
                raise m.Stop("failed")
            return ""
        assert any(str(a).endswith("verify_upgrade.py") for a in args)
        return "wrong"

    monkeypatch.setattr(m, "invoke", run)
    with pytest.raises(m.Stop) as error:
        m.verify_environment(tmp_path, "sha", "0.1.9")
    assert original.exists() and broken.exists()
    if failure == "interpreter":
        import base64

        def fail(options, status):
            status.update(switched=True, backup_verified=True, record="record.json")
            raise error.value

        monkeypatch.setattr(m, "execute", fail)
        payload = base64.b64encode(b'{"action":"upgrade"}').decode()
        monkeypatch.setattr(sys, "argv", ["maintenance.py", payload])
        m.main()
        assert json.loads(capsys.readouterr().err)["recovery"] == (
            "安装版本与目标发布版本不一致，请保持 MCP 停止运行，按照本次升级记录执行回滚。"
        )


@pytest.mark.parametrize("bad", ["handshake", "tools"])
def test_bad_stdio(tmp_path, monkeypatch, bad):
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    @asynccontextmanager
    async def transport(*args):
        yield None, None

    @asynccontextmanager
    async def session(*args):
        async def discover():
            return None

        async def tools():
            return SimpleNamespace(tools=[])

        yield SimpleNamespace(
            discover=discover,
            list_tools=tools,
            server_info=SimpleNamespace(version="0.1.8" if bad == "handshake" else "0.1.9"),
        )

    monkeypatch.setattr(smoke, "stdio_client", transport)
    monkeypatch.setattr(smoke, "ClientSession", session)
    with pytest.raises(RuntimeError, match="version" if bad == "handshake" else "tool"):
        asyncio.run(smoke.check(tmp_path, None, "0.1.9"))


@pytest.mark.parametrize("name", ["execute_run", "get_run"])
@pytest.mark.parametrize("case", ["empty", "missing", "wrong", "required", "valid"])
def test_identifier_contract(name, case):
    from types import SimpleNamespace

    fields = {
        "run_id": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "thread_id": {"type": ["null", "string"]},
    }
    schema = {"type": "object", "properties": fields}
    if case == "empty":
        fields.clear()
    elif case == "missing":
        del fields["run_id"]
    elif case == "wrong":
        fields["run_id"] = {"type": "integer"}
    elif case == "required":
        schema["required"] = ["run_id"]
    tools = [SimpleNamespace(name=name, input_schema=schema)]
    if case == "valid":
        smoke.check_identifiers(tools)
    else:
        with pytest.raises(smoke.PROBE["Fault"], match=f"SCHEMA_{name}_run_id") as exc:
            smoke.check_identifiers(tools)
        assert f"{name}.run_id" in m.PROBE["HINTS"][str(exc.value)]


async def test_installed_stdio_discovery(tmp_path, capsys, monkeypatch):
    from importlib.metadata import version

    original = smoke.check_identifiers

    def compare(tools):
        original(tools)
        assert len(tools) == 12
        for tool in tools:
            tool.input_schema.update(properties={}, required=[])
        with pytest.raises(smoke.PROBE["Fault"], match="run_id"):
            original(tools)

    monkeypatch.setattr(smoke, "check_identifiers", compare)
    await smoke.check(tmp_path, None, version(m.PACKAGE))
    assert json.loads(capsys.readouterr().out)["provider_requests"] == 0


def test_wrong_sdist(tmp_path):
    import io
    import tarfile

    package = tmp_path / "candidate.tar.gz"
    with tarfile.open(package, "w:gz") as archive:
        raw = f"Name: {m.PACKAGE}\nVersion: 0.1.7\n".encode()
        item = tarfile.TarInfo("package/PKG-INFO")
        item.size = len(raw)
        archive.addfile(item, io.BytesIO(raw))
    with pytest.raises(ValueError):
        candidate.check_archive(package, "0.1.9")


@pytest.mark.parametrize("flag", ["assume-unchanged", "skip-worktree"])
def test_index_hidden_change(repo, flag):
    path = repo / "data.md"
    m.git(repo, "update-index", "--" + flag, "data.md")
    before = m.git(repo, "ls-files", "-v")
    m.clean(repo)
    path.write_bytes(b"text\r\n")
    m.clean(repo)
    path.write_bytes(b"hidden")
    assert not m.git(repo, "diff", "--name-only")
    with pytest.raises(m.Stop):
        m.check_switch(repo, "HEAD")
    assert path.read_bytes() == b"hidden"
    assert m.git(repo, "ls-files", "-v") == before
    path.unlink()
    with pytest.raises(m.Stop):
        m.clean(repo)


def create_binding(db, work):
    import hashlib

    db.execute(
        "create table records(kind TEXT NOT NULL,key TEXT NOT NULL,"
        "value TEXT NOT NULL,primary key(kind,key))"
    )
    row = json.dumps(
        {"workspace": str(work), "thread_id": "fixture"},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    db.execute(
        "insert into records values('binding',?,?)",
        ("run_" + hashlib.sha256(row.encode()).hexdigest(), row),
    )


@pytest.mark.parametrize("external", [False, True])
def test_registry_evidence(tmp_path, monkeypatch, external):
    monkeypatch.setattr(m, "ROOT", tmp_path / "tools")
    project = tmp_path / "install"
    project.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    root = tmp_path / "custom" if external else project
    states = [str(root)] if external else []
    folder = root / ".replicator"
    folder.mkdir(parents=True)
    backup = tmp_path / "backup"

    def check(empty=True):
        return m.sources(project, backup, [] if empty else [str(work)], states, empty)

    assert check() == [folder]
    db = folder / "task-registry.sqlite"

    def reject():
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        with pytest.raises(m.Stop, match="状态目录"):
            check()
        assert not backup.exists()
        assert before == {p.name: p.read_bytes() for p in folder.iterdir()}

    for name in (
        "journal.sqlite",
        "journal.sqlite-wal",
        "other-task",
        db.name,
        db.name + "-journal",
    ):
        item = folder / name
        item.write_bytes(b"bad")
        reject()
        item.unlink()
    source = tmp_path / "db"
    conn = sqlite3.connect(source)
    try:
        conn.execute("pragma journal_mode=wal")
        create_binding(conn, work)
        conn.commit()
        for suffix in ("-wal", "-shm", ""):
            (folder / (db.name + suffix)).write_bytes((tmp_path / ("db" + suffix)).read_bytes())
            reject()
        with pytest.raises(m.Stop, match="REGISTRY_WAL_INVALID"):
            check(False)
    finally:
        conn.close()
    conn = sqlite3.connect(db)
    conn.execute("update records set key='wrong'")
    conn.commit()
    reject()
    conn.execute("delete from records")
    conn.commit()
    conn.close()
    assert check() == [folder]


@windows
@pytest.mark.parametrize("action", ["upgrade", "rollback"])
def test_manual_precheck(maintenance_tools, action, tmp_path):
    tools = maintenance_tools
    project = tmp_path / "missing"
    args = (
        ["-Record", "unused"]
        if action == "rollback"
        else [
            "-Tag",
            "v0.1.10",
            "-ExpectedCommit",
            "a" * 40,
            "-BackupRoot",
            tmp_path / "backup",
            "-NoWorkspace",
        ]
    )

    def invoke(code):
        proc = subprocess.run(
            [
                "pwsh",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                tools / f"scripts/{action}.ps1",
                "-ProjectDir",
                project,
                *args,
            ],
            capture_output=True,
            timeout=30,
        )
        assert proc.returncode and not proc.stdout
        result = json.loads(proc.stderr)
        assert result["code"] == code and result["switched"] is False
        assert not (tmp_path / "backup").exists()

    invoke("PROJECT_NOT_FOUND" if action == "upgrade" else "RECORD_INVALID")
    project.mkdir()
    original = project / "sample"
    original.write_bytes(b"unchanged")
    module = tools / "scripts/verify_release.py"
    module.write_text("# older module without HISTORY\n")
    invoke("TOOL_SOURCE_INVALID")
    m.git(tools, "update-index", "--assume-unchanged", "scripts/verify_release.py")
    assert not m.git(tools, "status", "--porcelain")
    invoke("TOOL_SOURCE_INVALID")
    (tools / "scripts/maintenance-entry.ps1").write_text("throw 'wrong entry'")
    invoke("TOOL_SOURCE_INVALID")
    assert original.read_bytes() == b"unchanged" and list(project.iterdir()) == [original]


@windows
@pytest.mark.parametrize("action", ["upgrade", "rollback"])
def test_missing_argument_stops_before_uv(action, maintenance_tools):
    result = subprocess.run(
        [
            "pwsh",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            maintenance_tools / f"scripts/{action}.ps1",
            "-ProjectDir",
            "private-placeholder",
            "-ProxyMode",
            "direct",
        ],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode and not result.stdout
    assert json.loads(result.stderr)["code"] == "PARAMETER_INVALID"
    assert b"private-placeholder" not in result.stderr


def test_stopped_store(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "ROOT", tmp_path / "tools")
    project = tmp_path / "app"
    folder = project / ".replicator"
    folder.mkdir(parents=True)
    backup = tmp_path / "backup"
    with pytest.raises(m.Stop, match="第 1 个工作区"):
        m.sources(project, backup, [str(tmp_path / "missing")], [], False)
    db = folder / "task-registry.sqlite"
    db.touch()
    with pytest.raises(m.RegistryStop):
        m.sources(project, backup, [], [], True)
    assert db.read_bytes() == b"" and not backup.exists()


@windows
@pytest.mark.parametrize("failure", ["sync", "check", "switch", "wrong", "stale", "ok"])
def test_one_record_round_trip(repo, tmp_path, monkeypatch, failure):
    """Exercise actual directory moves, backup and rollback with simulated Git and uv."""
    source = m.KNOWN["0.1.8"]
    target = "b" * 40
    tools = tmp_path / "tools"
    workspace = tmp_path / "project one"
    workspace.mkdir()
    (workspace / "success.png").write_bytes(b"image")
    backup = tmp_path / "safe copies"
    env = repo / ".venv"
    python = env / "Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"original")
    (env / "orjson.pyd").write_bytes(b"retired")
    head = source
    events = []

    def git(path, *args):
        nonlocal head
        if args[0] == "switch":
            if failure == "switch":
                raise m.Stop("switch")
            head = "e" * 40 if failure == "wrong" else head if failure == "stale" else args[-1]
        return target if path == tools else head

    def sync(*args, **kwargs):
        if args[1] == "pip":
            assert "--no-deps" in args and "--editable" in args
            assert python.read_bytes() == b"original" and head == source
            events.append("refresh")
            return
        assert args[:2] == ("uv", "sync") and not env.exists()
        events.append("sync")
        python.parent.mkdir(parents=True)
        python.write_bytes(b"replacement")
        if failure == "sync":
            raise m.Stop("sync")

    def check(path, sha, version):
        events.append("check")
        if sha == target and failure == "check":
            raise m.Stop("check")

    monkeypatch.setattr(m, "ROOT", tools)
    monkeypatch.setattr(m, "git", git)
    monkeypatch.setattr(m, "project_version", lambda p, h: "0.1.8" if h == source else "0.1.9")
    monkeypatch.setattr(m, "changes", lambda *a: {})
    for func in ("qualify", "idle", "clean", "verify_tag", "check_switch", "protect"):
        monkeypatch.setattr(m, func, lambda *a, **kw: None)
    original = m.invoke
    monkeypatch.setattr(
        m,
        "invoke",
        lambda *args, **kw: sync(*args, **kw) if args[0] == "uv" else original(*args, **kw),
    )
    monkeypatch.setattr(m, "verify_environment", check)
    opt = dict(
        action="upgrade",
        materials={"source": source, "data_format": "unchanged"},
        point=lambda path: None,
        commit=target,
        tag="v0.1.9",
        workspaces=[str(workspace)],
        states=[],
        empty=False,
        backup=str(backup),
    )
    status = {}
    if failure in {"wrong", "stale"}:
        with pytest.raises(m.Stop):
            m.maintain(repo, opt, status)
        assert not events
        return
    if failure == "ok":
        m.maintain(repo, opt, status)
    else:
        with pytest.raises(m.Stop, match=failure):
            m.maintain(repo, opt, status)
    if failure == "switch":
        assert not events and python.read_bytes() == b"original" and head == source
        return
    assert events == (["sync"] if failure == "sync" else ["sync", "check"])
    assert not (env / "orjson.pyd").exists()
    record = Path(status["record"])
    with pytest.raises(m.Stop, match="RECORD_INVALID"):
        m.load_record(tmp_path / "other", record, target)
    saved = Path(json.loads(record.read_text("utf8"))["saved_env"]) / "Scripts/python.exe"
    saved.rename(saved.with_suffix(".off"))
    assert m.load_record(repo, record, target)["source"] == source
    saved.with_suffix(".off").rename(saved)
    (workspace / "receipt").write_bytes(b"pending")
    m.maintain(
        repo,
        dict(
            action="rollback", record=str(record), workspaces=[], states=[], point=lambda path: None
        ),
        {},
    )
    assert head == source and python.read_bytes() == b"original"
    assert (workspace / "receipt").read_bytes() == b"pending"
    assert (workspace / "success.png").read_bytes() == b"image"
    assert json.loads(record.read_text("utf8"))["stage"] == "rolled_back"
    assert events.count("sync") == 1 and events[-2:] == ["refresh", "check"]


def test_image_runtime():
    smoke.PROBE["image_check"]()


def test_no_untrusted_error_echo(monkeypatch, capsys):
    import base64

    def fail(options, status):
        status.update(stage="安装依赖", switched=True, backup_verified=True, record="record.json")
        raise OSError("private-placeholder")

    monkeypatch.setattr(m, "execute", fail)
    payload = base64.b64encode(b'{"action":"upgrade"}').decode()
    monkeypatch.setattr(sys, "argv", ["maintenance.py", payload])
    assert m.main() == 1
    result = capsys.readouterr()
    assert not result.out and "private-placeholder" not in result.err
    assert "rollback.ps1" in json.loads(result.err)["recovery"]


def test_intent_to_add(repo):
    path = repo / "local.py"
    path.write_bytes(b"local")
    m.git(repo, "add", "-N", path.name)
    before = m.git(repo, "status", "--porcelain")
    for overwrite in (False, True):
        with pytest.raises(m.Stop, match="git add -N"):
            m.changes(repo, overwrite)
        assert path.read_bytes() == b"local"
        assert m.git(repo, "status", "--porcelain") == before
        assert not m.git(repo, "diff", "--cached", "--name-only")


@pytest.mark.parametrize(
    "kind", ["staged", "disk", "deleted", "secret", "added", "staged_delete", "empty"]
)
def test_source_layers(repo, tmp_path, kind):
    path = repo / "data.md"
    if kind == "staged_delete":
        m.git(repo, "rm", "data.md")
    elif kind == "deleted":
        path.unlink()
    else:
        if kind in {"added", "empty"}:
            path = repo / "new.txt"
        path.write_bytes(b"TOKEN=fixtureprivate" if kind == "secret" else b"index")
        if kind == "empty":
            path.write_bytes(b"")
        if kind != "disk":
            m.git(repo, "add", path.name)
        path.write_bytes(b"work")
    with pytest.raises(m.Stop):
        m.changes(repo)
    if kind == "secret":
        with pytest.raises(m.Stop):
            m.changes(repo, True)
        return
    items = m.changes(repo, True)
    info = m.source_copy(tmp_path, items)
    assert len(info["id"]) == 64
    m.git(repo, "restore", "--source=HEAD", "--staged", "--worktree", "--", *items)
    assert not m.changes(repo)
    m.restore_copy(repo, m.read_copy(tmp_path, info))
    assert m.changes(repo, True) == items
    info["id"] = "bad"
    with pytest.raises(m.Stop):
        m.read_copy(tmp_path, info)


def test_conflicts():
    for other in ("abc/A", "abc", "ABC/a/b"):
        with pytest.raises(m.Stop):
            m.conflicts([other], ["abc/a"])
    m.conflicts(["abc/b"], ["abc/a"])


async def test_pages():
    from types import SimpleNamespace

    async def more(params=None):
        return SimpleNamespace(
            tools=[params.cursor if params else "a"], next_cursor=None if params else "b"
        )

    assert await smoke.pages(more, "tools") == ["a", "b"]


@pytest.mark.parametrize(
    "member", ["../test", ".env", "src/.replicator/db", "root/products/test.png"]
)
def test_private_members(member):
    with pytest.raises(ValueError):
        candidate.members([member])


@pytest.mark.parametrize("layer", ["ignored", "index", "disk", "normal"])
def test_private_config_layers(repo, layer, capsys):
    path = repo / ("config.local.json" if layer == "ignored" else "settings.json")
    (repo / ".git/info/exclude").write_text("config.local.json\n")
    key = json.dumps({"ZHENZHEN_GEMINILLM_API_KEY": "test-value-only"})
    path.write_text(key if layer == "index" else '{"color":"blue"}')
    m.git(repo, "add", "-f", path.name)
    path.write_text(key if layer == "disk" else '{"color":"red"}')
    before = m.git(repo, "status", "--porcelain")
    for overwrite in (False, True):
        if layer == "normal" and overwrite:
            assert path.name in m.changes(repo, True)
        else:
            with pytest.raises(m.Stop) as exc:
                m.changes(repo, overwrite)
            assert "test-value-only" not in str(exc.value)
    assert m.git(repo, "status", "--porcelain") == before
    assert "test-value-only" not in str(capsys.readouterr())


@pytest.mark.parametrize("wheel", [True, False])
@pytest.mark.parametrize(
    "name",
    [
        ".env.local",
        ".env.backup",
        "auth.local.json",
        ".env.example",
        "filled",
        "normal.json",
        ".local/manuals/v1.0.0/MANUAL.md",
        "backups/record.json",
    ],
)
def test_private_package(tmp_path, wheel, name):
    import io
    import tarfile

    path = tmp_path / ("fixture.whl" if wheel else "fixture.tar.gz")
    template = b"ZHENZHEN_GEMINILLM_API_KEY=\r\nZHENZHEN_GPTIMAGEGEN_API_KEY=\n"
    if name == "filled":
        template += b"API_KEY=fixture"
    files = {
        "test.dist-info/METADATA"
        if wheel
        else "test/PKG-INFO": b"Name: ecommerce-image-replicator-mcp\nVersion: 0.1.10\n",
        "test/src/" + (".env.example" if name == "filled" else name): template,
    }
    if wheel:
        with zipfile.ZipFile(path, "w") as package:
            for member, data in files.items():
                package.writestr(member, data)
    else:
        with tarfile.open(path, "w:gz") as package:
            for member, data in files.items():
                info = tarfile.TarInfo(member)
                info.size = len(data)
                package.addfile(info, io.BytesIO(data))
    if name in (".env.example", "normal.json"):
        candidate.check_archive(path, "0.1.10")
    else:
        with pytest.raises(ValueError, match="Unsafe archive|Private template"):
            candidate.check_archive(path, "0.1.10")


@pytest.mark.parametrize(
    "version",
    ["0.1.7", "0.1.8", "0.1.9", "0.1.10", "0.1.11", "0.1.12", "0.1.13", "0.1.14", "0.1.15"],
)
def test_source_matrix(version, monkeypatch):
    sha = m.KNOWN[version]
    m.require_source(version, sha)
    assert {"0.1.10", "0.1.11", "0.1.12", "0.1.13", "0.1.14"}.isdisjoint(
        m.RELEASE["HISTORY"]
    ) and len(sha) == 40
    if version == "0.1.15":
        assert sha == "f071500a3bdc7698e78f0dfd1680af26f163c8f6"
    if version == "0.1.14":
        assert sha == "23db390215679d615adb6685834c6b4dad9ace51"
    if version == "0.1.13":
        assert sha == "2596b76605d7dc190064d36a86ef45c2e7e96127"
    with pytest.raises(m.Stop):
        m.require_source(version, "f" * 40)

    def show(root, action, ref):
        return (
            ("[project]" if ref.endswith("toml") else "[[package]]")
            + chr(10)
            + f'name="{m.PACKAGE}"'
            + chr(10)
            + f'version="{version if ref.endswith("toml") else "0"}"'
        )

    monkeypatch.setattr(m, "git", show)
    with pytest.raises(m.Stop, match="锁"):
        m.project_version(ROOT, sha)


@pytest.mark.component
@pytest.mark.parametrize(
    "version,flags,ok", [("0.12.6", True, False), ("0.12.7", True, True), ("0.12.23", False, False)]
)
def test_uv_selection(tmp_path, version, flags, ok, monkeypatch):
    binary = tmp_path / "uv.exe"
    binary.touch()
    monkeypatch.setenv("REPLICATOR_UV", "")

    def invoke(*args):
        assert os.environ["REPLICATOR_UV"] == str(binary)
        if args[1] == "--version":
            return "uv " + version
        return "--no-dev --locked --check --python --offline" if flags else "--check"

    monkeypatch.setattr(m, "invoke", invoke)
    if ok:
        m.check_uv(dict(uv=str(binary)), {})
    else:
        with pytest.raises(m.Stop, match="UV_INVALID"):
            m.check_uv(dict(uv=str(binary)), {})


@windows
@pytest.mark.component
def test_interrupted_lock(tmp_path):
    a, b = tmp_path / "absent", tmp_path / "second"
    record = tmp_path / "external" / "record.json"
    with m.exclusive(a) as save, m.exclusive(b):
        save(record)
        with pytest.raises(m.Stop):
            with m.exclusive(a):
                pass
    with pytest.raises(m.Stop, match="PENDING"):
        with m.exclusive(a):
            pass
    with m.exclusive(a, record) as save:
        save(None)
    with m.exclusive(a):
        assert not a.exists()


@pytest.mark.component
def test_record_without_install(tmp_path, monkeypatch):
    root = tmp_path / "missing"
    folder = tmp_path / ("replicator-" + "d" * 32)
    folder.mkdir()
    record = folder / "record.json"
    source = m.KNOWN["0.1.10"]
    data = dict(
        format=3,
        source=source,
        target="c" * 40,
        tool="d" * 40,
        project=str(root),
        backup=str(folder),
        backup_id=folder.name,
        stage="switching",
        last_completed=5,
        failure_stage="switch",
        states=[],
        workspaces=[],
        data_format="unchanged",
        saved_env=str(root / ".git" / folder.name / "environment"),
        verified=False,
    )
    monkeypatch.setattr(m, "git", lambda *args: data["tool"])
    m.atomic(record, data)
    status = {}
    assert m.describe_record(root, record, status) == data
    assert status["failure_stage"] == "switch" and not status["backup_verified"]
    with pytest.raises(m.Stop):
        m.load_record(root, record, None)
    data["format"] = 2
    m.atomic(record, data)
    with pytest.raises(m.Stop, match="OLD_RECORD"):
        m.record_info(root, record)
    assert not root.exists()


@pytest.mark.component
def test_bad_lock_revision(monkeypatch):
    monkeypatch.setattr(m, "git", lambda *a: "version=2")
    with pytest.raises(m.Stop, match="UV_INVALID"):
        m.check_lock(ROOT, "a" * 40)


@pytest.mark.component
@pytest.mark.parametrize("action", ["install", "diagnose", "uninstall"])
def test_new_entrances_reject_overwrite(maintenance_tools, tmp_path, action):
    p = subprocess.run(
        [
            "pwsh",
            "-NoProfile",
            "-File",
            maintenance_tools / f"scripts/{action}.ps1",
            "-ProjectDir",
            tmp_path,
            "-Overwrite",
        ],
        capture_output=True,
    )
    assert p.returncode and not p.stdout and json.loads(p.stderr)["code"] == "PARAMETER_INVALID"


@windows
@pytest.mark.integration
def test_install_and_uninstall_stop_before_writes(repo, monkeypatch):
    with pytest.raises(m.Stop, match="NOT_EMPTY"):
        m.install(repo, dict(tag="v0.1.11", commit="c" * 40), {})
    original = (repo / "data.md").read_bytes()
    monkeypatch.setattr(m, "idle", lambda *args: (_ for _ in ()).throw(m.Stop("busy")))
    with pytest.raises(m.Stop, match="busy"):
        m.uninstall(repo, {}, {})
    assert (repo / "data.md").read_bytes() == original


@pytest.mark.component
def test_install_and_upgrade_share_target_check(tmp_path, monkeypatch):
    monkeypatch.delenv("REPLICATOR_RELEASE_RECORD", raising=False)
    monkeypatch.setitem(m.RELEASE, "official", lambda *args: pytest.fail("network"))
    monkeypatch.setattr(m, "ROOT", tmp_path / "tools")
    dest = tmp_path / "missing"
    with pytest.raises(m.Stop, match="正式"):
        m.install(dest, dict(tag="v0.1.11", commit="a" * 40), {})
    assert not dest.exists()
    for overwrite in [True, False]:
        monkeypatch.setattr(m, "git", lambda *args: m.KNOWN["0.1.10"])
        monkeypatch.setattr(m, "project_version", lambda *args: "0.1.10")
        with pytest.raises(m.Stop, match="正式"):
            m.prepare_upgrade(
                dest,
                dict(
                    tag="v0.1.11",
                    commit="a" * 40,
                    backup=str(tmp_path / "backup"),
                    overwrite=overwrite,
                    states=[],
                    workspaces=[],
                ),
                {},
            )
        assert not (tmp_path / "backup").exists()


@pytest.mark.component
@pytest.mark.parametrize("missing", ["bundle", "cache", "data"])
def test_incomplete_recovery_stops_before_checkout(tmp_path, monkeypatch, missing):
    project = tmp_path / "absent"
    bundle = tmp_path / "original.bundle"
    bundle.write_bytes(b"copy")
    cache = tmp_path / "dependencies"
    if missing != "cache":
        cache.mkdir()
    data = dict(
        bundle=bundle.name,
        cache=cache.name,
        python=str(tmp_path / "python.exe"),
        bundle_sha256=m.digest(bundle),
        python_version="3.12.14",
        files={str(tmp_path / "workspace"): {}},
    )
    Path(data["python"]).touch()
    if missing == "bundle":
        bundle.write_bytes(b"damaged")
    monkeypatch.setattr(m, "load_record", lambda *args: data)
    monkeypatch.setattr(m, "invoke", lambda *args: "3.12.14")
    monkeypatch.setattr(m, "git", lambda *args: pytest.fail("must not switch"))
    with pytest.raises(m.Stop, match="DATA_MISSING" if missing == "data" else "RECOVERY_MISSING"):
        m.recover_root(project, tmp_path / "record.json", {})
    assert not project.exists()


@pytest.mark.component
def test_diagnose_missing_interpreter_is_read_only(tmp_path, monkeypatch):
    root = tmp_path / "existing"
    root.mkdir()
    monkeypatch.setattr(m, "origin", lambda p: None)
    monkeypatch.setattr(m, "git", lambda *args: m.KNOWN["0.1.10"])
    monkeypatch.setattr(m, "changes", lambda *args: None)
    monkeypatch.setattr(m, "project_version", lambda *args: "0.1.10")
    monkeypatch.setattr(m, "probe_result", lambda *args: pytest.fail("no protocol"))
    monkeypatch.setenv("UV_OFFLINE", "1")
    status = {}
    with pytest.raises(m.Stop, match="解释器"):
        m.diagnose(root, dict(workspaces=[], states=[]), status)
    assert status["checks"]["dependencies"] == "异常"
    assert status["checks"]["protocol"] == "未验证"
    assert not list(root.iterdir())


@pytest.fixture
def recovery(repo, tmp_path, monkeypatch):
    """Two local commits, an original bundle and a format 3 record. No remote access."""

    def commit(version):
        (repo / "pyproject.toml").write_text(
            f'[project]\nname="{m.PACKAGE}"\nversion="{version}"\n'
        )
        (repo / "uv.lock").write_text(
            f'version=1\n[[package]]\nname="{m.PACKAGE}"\nversion="{version}"\n'
        )
        m.git(repo, "add", "pyproject.toml", "uv.lock")
        m.git(
            repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            version,
        )
        return m.git(repo, "rev-parse", "HEAD")

    source = commit("0.1.9")
    monkeypatch.setitem(m.KNOWN, "0.1.9", source)
    m.git(repo, "tag", "v0.1.9")
    target = commit("0.1.10")
    folder = tmp_path / "backups" / ("replicator-" + "a" * 32)
    cache = folder / "dependencies"
    cache.mkdir(parents=True)
    bundle = folder / "original.bundle"
    m.git(repo, "bundle", "create", bundle, "refs/tags/v0.1.9")
    py = Path(sys._base_executable).resolve(strict=True)
    record = folder / "record.json"
    saved = repo / ".git" / folder.name / "environment"
    m.atomic(
        record,
        dict(
            format=3,
            project=str(repo),
            backup=str(folder),
            backup_id=folder.name,
            source=source,
            target=target,
            tool=m.git(m.ROOT, "rev-parse", "HEAD"),
            saved_env=str(saved),
            stage="complete",
            last_completed=8,
            data_format="unchanged",
            bundle=bundle.name,
            bundle_sha256=m.digest(bundle),
            cache=cache.name,
            python=str(py),
            python_version=m.invoke(py, "--version"),
            lock_sha256=m.hashlib.sha256(
                m.git(repo, "show", source + ":uv.lock").encode()
            ).hexdigest(),
            files={},
            source_copy=None,
            states=[],
            workspaces=[],
            verified=True,
        ),
    )
    current = repo / ".venv/Scripts/python.exe"
    current.parent.mkdir(parents=True)
    current.write_bytes(b"current")
    (repo / ".env").write_bytes(b"# retained")
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "outside"))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    return record


@windows
@pytest.mark.component
@pytest.mark.parametrize("missing_root", [False, True])
def test_recovery_materials_before_switch(repo, recovery, monkeypatch, missing_root):
    cache = recovery.parent / "dependencies"
    data = recovery.read_bytes()

    def state():
        return (
            m.git(repo, "rev-parse", "HEAD"),
            m.git(repo, "ls-files", "--stage"),
            (repo / ".venv/Scripts/python.exe").read_bytes(),
            (repo / ".env").read_bytes(),
        )

    before = state()
    if missing_root:
        repo.rename(repo.with_name("displaced"))
    real = m.invoke

    def invoke(*args, **kw):
        if args[0] != "uv":
            return real(*args, **kw)
        env = kw["env"]
        assert env["UV_OFFLINE"] == "1" and Path(env["UV_CACHE_DIR"]) == cache
        assert not Path(env["UV_PROJECT_ENVIRONMENT"]).is_relative_to(repo)
        if args[1] == "sync":
            assert "--locked" in args and "--dry-run" not in args
            assert m.git(kw["cwd"], "rev-parse", "HEAD") == m.KNOWN["0.1.9"]
            m.require(all((cache / p).exists() for p in ("runtime", "build")), "missing")

    monkeypatch.setattr(m, "invoke", invoke)
    monkeypatch.setattr(m, "idle", lambda *_: None)
    for material in ("runtime", "build"):
        with pytest.raises(m.Stop, match="RECOVERY_MISSING"):
            m.recover_root(repo, recovery, {})
        assert recovery.read_bytes() == data
        assert (not repo.exists()) if missing_root else state() == before
        (cache / material).touch()
    m.recover_root(repo, recovery, {})
    assert m.git(repo, "rev-parse", "HEAD") == (m.KNOWN["0.1.9"] if missing_root else before[0])


@windows
@pytest.mark.component
def test_saved_environment_checks_only_editable_build(repo, recovery, monkeypatch):
    before = recovery.read_bytes()
    data = json.loads(before)
    python = Path(data["saved_env"]) / "Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"saved")
    cache = recovery.parent / "dependencies"
    original = m.invoke
    attempts = []

    def invoke(*args, **kw):
        if args[:3] != ("uv", "pip", "install"):
            assert args[:2] != ("uv", "sync")
            return original(*args, **kw)
        assert "--no-deps" in args and "--editable" in args
        assert kw["env"]["UV_OFFLINE"] == "1"
        assert Path(kw["env"]["UV_CACHE_DIR"]) == cache
        assert m.git(kw["cwd"], "rev-parse", "HEAD") == data["source"]
        target = Path(args[args.index("--python") + 1])
        assert target.is_file() and not target.is_relative_to(repo)
        attempts.append(target)
        m.require((cache / "build").exists(), "missing build dependency")

    monkeypatch.setattr(m, "invoke", invoke)
    index = m.git(repo, "ls-files", "--stage")
    with pytest.raises(m.Stop, match="RECOVERY_MISSING"):
        m.recover_root(repo, recovery, {})
    assert recovery.read_bytes() == before and python.read_bytes() == b"saved"
    assert m.git(repo, "rev-parse", "HEAD") == data["target"]
    assert m.git(repo, "ls-files", "--stage") == index
    assert (repo / ".venv/Scripts/python.exe").read_bytes() == b"current"
    assert (repo / ".env").read_bytes() == b"# retained"
    (cache / "build").touch()
    m.recover_root(repo, recovery, {})
    assert len(attempts) == 2 and all(not p.exists() for p in attempts)


@windows
@pytest.mark.component
@pytest.mark.parametrize("case", ["README.md", "dependency", "custom", "no-env"])
def test_uninstall_all_or_stop(repo, monkeypatch, case):
    import win32con
    import win32file

    sha = m.git(repo, "rev-parse", "HEAD")
    monkeypatch.setitem(m.KNOWN, "0.1.10", sha)
    monkeypatch.setattr(m, "project_version", lambda *_: "0.1.10")
    (repo / "README.md").write_bytes(b"readable")
    m.git(repo, "add", "README.md")
    m.git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "readme",
    )
    monkeypatch.setitem(m.KNOWN, "0.1.10", m.git(repo, "rev-parse", "HEAD"))
    original = m.invoke

    def invoke(*args, **kw):
        if args[0] == "pwsh":
            return ""
        if str(args[0]).endswith("python.exe"):
            return "0.1.10"
        return original(*args, **kw)

    monkeypatch.setattr(m, "invoke", invoke)
    env = repo / ".venv"
    retained = [repo / "member-helper.ps1", repo / ".env", repo / ".git/backup"]
    for p in retained:
        p.write_bytes(b"keep")
    custom = env / "Scripts/member-helper.ps1"
    dep = env / "Lib/site-packages/example.py"
    if case != "no-env":
        record = dep.parent / "example.dist-info/RECORD"
        record.parent.mkdir(parents=True)
        record.write_bytes(b"example.py,,\nexample.dist-info/RECORD,,\n")
        dep.write_bytes(b"pass")
        (env / "Scripts").mkdir()
        (env / "Scripts/python.exe").touch()
        (env / "pyvenv.cfg").touch()
    opts = dict(workspaces=[], states=[])
    if case != "no-env":
        from contextlib import ExitStack

        status = {}
        with ExitStack() as stack:
            if case == "custom":
                custom.write_bytes(b"keep")
            else:
                file = dep if case == "dependency" else repo / "README.md"
                handle = win32file.CreateFile(
                    str(file),
                    win32con.GENERIC_READ,
                    win32con.FILE_SHARE_READ,
                    None,
                    win32con.OPEN_EXISTING,
                    0,
                    None,
                )
                stack.callback(handle.Close)
                assert file.read_bytes()
            with pytest.raises(m.Stop, match="环境归属|卸载路径占用"):
                m.uninstall(repo, opts, status)
            assert status["removed"] == 0 and not m.git(repo, "ls-files", "--deleted")
            assert dep.read_bytes() == b"pass"
            if case == "custom":
                assert custom.read_bytes() == b"keep"
                custom.rename(repo / "migrated.ps1")
    m.uninstall(repo, opts, {})
    assert not env.exists() and not (repo / "README.md").exists()
    assert all(p.read_bytes() == b"keep" for p in retained)


@windows
@pytest.mark.component
@pytest.mark.parametrize("empty_dir", [False, True])
def test_install_prepares_before_clone(repo, tmp_path, monkeypatch, empty_dir):
    project = tmp_path / "destination"
    if empty_dir:
        project.mkdir()
    sha = m.git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(m, "ROOT", repo)
    monkeypatch.setattr(m, "target_release", lambda *_: None)
    monkeypatch.setattr(m, "check_lock", lambda *_: None)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))
    cache = tmp_path / "cache"
    cache.mkdir()
    package = cache / "dependency"
    original = m.invoke

    def invoke(*args, **kwargs):
        if args[0] != "uv":
            return original(*args, **kwargs)
        assert args[1] == "sync" and "--locked" in args
        if "--dry-run" in args:
            return
        env = kwargs["env"]
        assert env["UV_OFFLINE"] == "1" and Path(env["UV_CACHE_DIR"]) == cache
        if kwargs["cwd"] != project:
            assert not Path(env["UV_PROJECT_ENVIRONMENT"]).is_relative_to(project)
            assert not project.exists() or not any(project.iterdir())
        m.require(package.exists(), "missing package")
        (kwargs["cwd"] / "entry").write_text(str(kwargs["cwd"]), encoding="utf8")

    def verify(path, commit, version):
        assert (path / "entry").read_text("utf8") == str(project)
        assert commit == sha and version == "0.1.10"

    monkeypatch.setattr(m, "invoke", invoke)
    monkeypatch.setattr(m, "verify_environment", verify)
    opt = dict(tag="v0.1.10", commit=sha)
    with pytest.raises(m.Stop, match="missing package"):
        m.install(project, opt, {})
    assert project.exists() == empty_dir
    assert not empty_dir or not any(project.iterdir())
    package.touch()
    status = {}
    m.install(project, opt, status)
    assert status["marker"] == "INSTALL_OK"


@windows
@pytest.mark.component
@pytest.mark.parametrize("case", ["failed", "unreadable", "mismatch"])
def test_pending_reports_previous_only(repo, recovery, monkeypatch, capsys, case):
    import base64

    data = json.loads(recovery.read_bytes())
    data.update(stage="rolling_back", last_completed=5, failure_stage="恢复原环境")
    if case == "mismatch":
        data["project"] = "other-private-instance"
    m.atomic(recovery, data)
    if case == "unreadable":
        recovery.write_bytes(b"private contents")
    before = recovery.read_bytes()
    with m.exclusive(repo) as point:
        point(recovery)

    def blocked(options, status):
        with m.exclusive(repo, status=status):
            pytest.fail("pending not blocked")

    monkeypatch.setattr(m, "execute", blocked)
    payload = base64.b64encode(b'{"action":"upgrade"}').decode()
    monkeypatch.setattr(sys, "argv", ["maintenance", payload])
    assert m.main() == 1
    out = capsys.readouterr()
    assert not out.out and len(out.err.splitlines()) == 1
    result = json.loads(out.err)
    assert result["code"] == "PENDING" and not result["restart"]
    assert "本次未开始" in result["recovery"] and "重试" not in out.err
    assert "只读诊断" in out.err and "保持停服" in out.err
    assert "private" not in out.err and "test clone" not in out.err
    assert result["previous"] == dict(
        backup_id=recovery.parent.name if case == "failed" else "未知",
        last_completed=5 if case == "failed" else "未知",
        failure_stage="恢复原环境" if case == "failed" else "未知",
        current=data["target"],
    )
    assert recovery.read_bytes() == before
    with m.exclusive(repo, recovery) as point:
        point(None)
    with m.exclusive(repo):
        pass


@windows
@pytest.mark.integration
def test_git_rollback_preserves_existing_data(repo, recovery, monkeypatch, capsys):
    """Run a real local Git rollback. Package installation and protocol use stand-ins."""
    data = json.loads(recovery.read_bytes())
    tools = repo.with_name("tool checkout")
    m.git(repo, "clone", "--no-local", repo, tools)
    monkeypatch.setattr(m, "ROOT", tools)
    data["tool"] = data["target"]
    m.atomic(recovery, data)
    original = Path(data["saved_env"]) / "Scripts/python.exe"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"previous")
    real = m.invoke
    builds = []

    def invoke(*args, **kw):
        if args[:3] == ("uv", "pip", "install"):
            assert "--editable" in args and "--no-deps" in args
            assert m.git(kw["cwd"], "rev-parse", "HEAD") == data["source"]
            builds.append("refresh" if kw["cwd"] == repo else "trial")
            m.require((recovery.parent / "dependencies/build").exists(), "backend unavailable")
            return ""
        return real(*args, **kw)

    def verify(path, sha, version):
        assert version == "0.1.9" and m.git(path, "rev-parse", "HEAD") == sha == data["source"]
        assert (path / ".venv/Scripts/python.exe").read_bytes() == b"previous"

    monkeypatch.setattr(m, "invoke", invoke)
    monkeypatch.setattr(m, "verify_environment", verify)
    monkeypatch.setenv("REPLICATOR_CHECK_ROOT", "")
    monkeypatch.setenv("REPLICATOR_ACL_ROOT", "")
    status = {}
    before = recovery.read_bytes()
    with m.exclusive(repo, recovery), pytest.raises(m.Stop, match="RECOVERY_MISSING"):
        m.recover_root(repo, recovery, status)
    assert recovery.read_bytes() == before and original.read_bytes() == b"previous"
    assert m.git(repo, "rev-parse", "HEAD") == data["target"]
    (recovery.parent / "dependencies/build").touch()
    with m.exclusive(repo, recovery) as point:
        m.recover_root(repo, recovery, status)
        m.maintain(
            repo,
            dict(action="rollback", record=str(recovery), states=[], workspaces=[], point=point),
            status,
        )
    assert (
        json.loads(capsys.readouterr().out)["marker"]
        == f"ROLLBACK_OK {data['source']} {data['backup_id']}"
    )
    assert (repo / ".env").read_bytes() == b"# retained"
    assert m.git(repo, "rev-parse", "HEAD") == data["source"]
    assert json.loads(recovery.read_bytes())["stage"] == "rolled_back"
    assert builds == ["trial", "trial", "refresh"]


@pytest.mark.component
def test_install_trial_canonical_temp_root(tmp_path, monkeypatch):
    alias = tmp_path / "subdir"
    alias.mkdir()
    original = m.tempfile.TemporaryDirectory

    def aliased_trial(**kwargs):
        trial = original(dir=tmp_path, **kwargs)
        trial.name = str(alias / ".." / Path(trial.name).name)
        return trial

    monkeypatch.setattr(m.tempfile, "TemporaryDirectory", aliased_trial)
    with m.installation_trial({}) as folder:
        assert Path(folder).parent == tmp_path.resolve()
        m.safe(Path(folder) / "uv.lock")
    assert not Path(folder).exists()


@pytest.mark.component
@pytest.mark.parametrize(
    "code, failures, expected", [(32, 0, 1), (32, 1, 2), (32, 6, 5), (5, 1, 1)]
)
@pytest.mark.parametrize("failed", [True, False])
def test_install_trial_cleanup(monkeypatch, code, failures, expected, failed):
    calls = []

    class Trial:
        name = "fixture"

        def cleanup(self):
            calls.append(1)
            if len(calls) <= failures:
                error = PermissionError()
                error.winerror = code
                raise error

    monkeypatch.setattr(m.tempfile, "TemporaryDirectory", lambda **kw: Trial())
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    status = {}
    with pytest.raises(m.Stop, match="missing package") if failed else nullcontext():
        with m.installation_trial(status):
            if failed:
                raise m.Stop("missing package")
    assert len(calls) == expected
    if failures >= expected:
        assert "fixture" in status["cleanup_warning"]
        assert ("解除占用" if code == 32 else "核对权限") in status["cleanup_warning"]
    else:
        assert not status


@windows
@pytest.mark.component
@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("release_early", [True, False])
def test_install_trial_windows_holder(tmp_path, monkeypatch, failed, release_early):
    monkeypatch.setattr(m.tempfile, "tempdir", str(tmp_path))
    status = {}
    child = None

    def release(_):
        if release_early:
            child.communicate(input="release", timeout=10)

    monkeypatch.setattr(m.time, "sleep", release)
    try:
        with pytest.raises(m.Stop, match="missing package") if failed else nullcontext():
            with m.installation_trial(status) as folder:
                cwd = Path(folder) / "candidate"
                cwd.mkdir()
                child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        "import sys; print('ready',flush=True); sys.stdin.read()",
                    ],
                    cwd=cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                assert child.stdout.readline().strip() == "ready"
                if failed:
                    raise m.Stop("missing package")
        assert Path(folder).exists() != release_early
        assert (folder in status.get("cleanup_warning", "")) != release_early
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.communicate(timeout=10)


@pytest.fixture
def package(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    names = (
        "uv.lock",
        "pyproject.toml",
        "runtime.txt",
        "ecommerce_image_replicator_mcp-0.1.13-py3-none-any.whl",
    )
    for name in names:
        (app / name).write_bytes(b"fixture")
    pins = dict(
        tag="v0.1.13",
        target="a" * 40,
        repository=m.REPO,
        platform="windows-x86_64",
        published="test",
        managed={n: m.digest(app / n) for n in names},
    )
    m.atomic(app / m.INSTANCE, m.instance(pins))
    monkeypatch.delenv("REPLICATOR_PREVIOUS", raising=False)
    return app, pins


@pytest.mark.parametrize(
    "bad", ["source", "entry", "commit", "manifest", "version", "git", "wheel", "missing", "ok"]
)
def test_managed_identity(package, bad):
    app, pins = package
    if bad == "git":
        (app / ".git").mkdir()
    elif bad == "missing":
        (app / m.INSTANCE).unlink()
    elif bad == "wheel":
        next(app.glob("*.whl")).write_bytes(b"changed")
    elif bad == "ok":
        assert m.package_files(app, pins) == set(pins["managed"]) | {m.INSTANCE}
        return
    else:
        m.atomic(app / m.INSTANCE, m.instance(pins) | {bad: "unknown"})
    with pytest.raises(m.Stop):
        m.package_files(app, pins)


@pytest.mark.parametrize("overwrite", [True, False])
def test_package_changes_never_overwritten(package, overwrite, monkeypatch):
    app, pins = package
    monkeypatch.setattr(m, "ROOT", app.parent / "tools")
    (app / "uv.lock").write_bytes(b"changed")
    opt = dict(
        backup=str(app.parent / "backup"), workspaces=[], states=[], empty=True, overwrite=overwrite
    )
    with pytest.raises(m.Stop, match="RECORD_INVALID"):
        m.package_upgrade(app, opt, {}, pins, None)
    assert (app / "uv.lock").read_bytes() == b"changed"
    assert not (app.parent / "backup").exists()


@pytest.mark.parametrize("case", ["dependency", "version", "protocol", "success"])
def test_package_probe_order(package, monkeypatch, case):
    app, _ = package
    python = app / ".venv/Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    calls = []

    def invoke(*args, **kw):
        if args[1] == "sync":
            assert "--locked" in args and "--check" in args
            if case == "dependency":
                raise m.Stop("dependencies")
        if args[0] == python:
            return "wrong" if case == "version" else "0.1.13"
        return ""

    def probe(*args):
        calls.append(args)
        assert args[0] == python
        if case == "protocol":
            raise m.Stop("protocol")
        return dict(
            status="passed",
            version="0.1.13",
            runtime="files+png+jpeg+ca+http",
            tools=12,
            resources=1,
            prompts=1,
            provider_requests=0,
        )

    monkeypatch.setattr(m, "invoke", invoke)
    monkeypatch.setattr(m, "probe_result", probe)
    with nullcontext() if case == "success" else pytest.raises(m.Stop):
        m.verify_environment(app, "wheel", "0.1.13")
    assert len(calls) == int(case in ("protocol", "success"))


@pytest.mark.parametrize("failure", ["trial", "busy", "ok", "unknown"])
def test_package_install_remove(package, monkeypatch, failure):
    app, pins = package
    pins_path = app.parent / "pins.json"
    m.atomic(pins_path, pins)
    monkeypatch.setenv("REPLICATOR_RELEASE_RECORD", str(pins_path))
    monkeypatch.setattr(m, "qualify", lambda *args: None)
    monkeypatch.setattr(m, "invoke", lambda *args: "uv 0.12.23")
    monkeypatch.setattr(m, "exclusive", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(m, "idle", lambda *args: None)
    monkeypatch.setattr(m, "check_access", lambda *a, **kw: m.require(failure != "busy", "busy"))
    if failure == "trial":

        def fail(path, pins):
            assert path != app.parent / "new"
            raise m.Stop("trial")

        monkeypatch.setattr(m, "deploy", fail)
        with pytest.raises(m.Stop):
            m.packaged(app.parent / "new", dict(action="install"), {}, None)
        assert not (app.parent / "new").exists()
        return
    (app / ".env").write_bytes(b"keep")
    if failure == "unknown":
        (app / ".venv").mkdir()
        (app / ".venv/user.txt").touch()
    with nullcontext() if failure == "ok" else pytest.raises(m.Stop):
        m.packaged(app, dict(action="uninstall", workspaces=[], states=[]), {}, None)
    assert (app / ".env").read_bytes() == b"keep"
    assert (app / "uv.lock").exists() == (failure != "ok")


@windows
@pytest.mark.parametrize("case", ["valid", "entry", "module", "publisher", "evidence", "asset"])
def test_external_launcher_rejects_before_start(tmp_path, case):
    import hashlib

    files = tmp_path / "files"
    files.mkdir()
    tools = tmp_path / "tools"
    evidence = files / "release-evidence.json"
    evidence.write_bytes(b"fixture")
    archive = files / "fixture-windows.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("scripts/maintenance-entry.ps1", b"fixture")
        z.writestr("scripts/maintenance.py", b"fixture")
        z.writestr("scripts/diagnose.ps1", "Write-Output 'LAUNCHED'")
        z.write(shutil.which("where.exe"), "private/pwsh/pwsh.exe")
    with zipfile.ZipFile(archive) as z:
        z.extractall(tools)
    for name in ("test.whl", "test.tar.gz"):
        (files / name).write_bytes(b"x")
    record = dict(
        platform="windows-x86_64",
        repository=m.REPO,
        published="test",
        target="a" * 40,
        packages=[
            dict(name=p.name, sha256=m.digest(p), size=p.stat().st_size)
            for p in files.iterdir()
            if p != evidence
        ],
        evidence_sha256=m.digest(evidence),
        bootstrap_sha256=hashlib.sha256(b"fixture").hexdigest(),
    )
    pins = tmp_path / "record.json"
    m.atomic(pins, record)
    if case in ("entry", "module", "asset", "evidence"):
        path = {
            "entry": tools / "scripts/maintenance-entry.ps1",
            "module": tools / "scripts/maintenance.py",
            "evidence": evidence,
            "asset": archive,
        }[case]
        path.write_bytes(b"changed")
    command = """function Get-AuthenticodeSignature { [pscustomobject]@{Status='NotSigned'} }
    $opts=@{}
    if ($env:CASE -eq 'publisher'){ $opts.Publishers=@{'scripts/diagnose.ps1'='invalid'} }
    & $env:SCRIPT -Pins $env:PINS -Files $env:FILES -Tools $env:TOOLS -Action diagnose @opts
    exit $LASTEXITCODE"""
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", command],
        capture_output=True,
        env=dict(
            os.environ,
            SCRIPT=str(ROOT / "scripts/start_windows.ps1"),
            PINS=str(pins),
            FILES=str(files),
            TOOLS=str(tools),
            CASE=case,
        ),
    )
    assert result.returncode != 0
    if case == "valid":
        # Harmless stand-in rejects the PowerShell flags after the verification step.
        assert "包外检查失败".encode() not in result.stderr
    else:
        assert "包外检查失败".encode() in result.stderr


@pytest.mark.parametrize(
    "fault",
    [
        "legacy",
        "identity",
        "missing",
        "cache",
        "conflict",
        "valid",
        "env",
        "root_env",
        "root",
        "previous",
        "cross",
    ],
)
def test_package_rollback_preflight(package, monkeypatch, fault):
    import shutil

    app, pins = package
    folder = app.parent / ("replicator-" + "f" * 32)
    original = folder / "original"
    shutil.copytree(app, original)
    record = folder / "record.json"
    data = dict(
        format=4,
        source=pins["target"],
        version=pins["tag"][1:],
        backup_id=folder.name,
        project=str(app),
        tool=str(m.ROOT),
        target=pins["target"],
        backup=str(folder),
        names=[p.name for p in app.iterdir()],
        old=pins,
        states=[],
        workspaces=[],
        empty=True,
        python=sys.executable,
        cache="dependencies",
        bundle="original.bundle",
        data_format="unchanged",
        verified=True,
        stage="complete",
        files={},
        hashes={p.name: m.digest(p) for p in app.iterdir()},
    )
    monkeypatch.setattr(m, "acl", lambda *args: "fixture")
    if fault in {"env", "root_env"}:
        config = app / ".env"
        config.write_bytes(b"saved")
        data["files"] = m.snapshot([config])
        config.rename(folder / "data-0")
    if fault in {"root_env", "root"}:
        shutil.rmtree(app)
    if fault in {"previous", "cross"}:
        previous = folder / "previous.json"
        m.atomic(previous, pins)
        wheel = next(app.glob("*.whl"))
        wheel.rename(app / wheel.name.replace("0.1.13", "0.1.14"))
        pins = dict(
            pins,
            tag="v0.1.14",
            target="b" * 40,
            managed={p.name: m.digest(p) for p in app.iterdir() if p.name != m.INSTANCE},
        )
        data["target"] = pins["target"]
        m.atomic(app / m.INSTANCE, m.instance(pins))
        monkeypatch.setenv("REPLICATOR_RELEASE_FILES", str(folder / "dist"))
        if fault == "cross":
            monkeypatch.setenv("REPLICATOR_PREVIOUS", str(previous))
    if fault == "legacy":
        data["format"] = 3
    if fault == "identity":
        data["project"] = "other"
    if fault == "conflict":
        (app / "uv.lock").write_bytes(b"unmanaged")
    if fault == "missing":
        shutil.rmtree(app)
    (folder / "dependencies").mkdir()
    m.atomic(record, data)
    monkeypatch.setattr(m, "idle", lambda *a: None)
    monkeypatch.setattr(m, "check_access", lambda *a, **kw: None)
    monkeypatch.setattr(m, "verify_environment", lambda *a: None)
    monkeypatch.setattr(m, "protect", lambda *a: None)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", "unused")

    def install(*args):
        assert os.environ["UV_OFFLINE"] == "1"
        assert Path(os.environ["UV_CACHE_DIR"]) == folder / "dependencies"
        m.require(fault not in {"missing", "cache"}, "RECOVERY_MISSING")

    monkeypatch.setattr(m, "install_wheel", install)
    points = []
    before = record.read_bytes()
    if fault in {"env", "root_env"}:
        status = {}
        with pytest.raises(m.Stop, match="DATA_MISSING"):
            m.package_rollback(app, {}, status, pins, record, points.append)
        assert not points and not status.get("switched") and record.read_bytes() == before
        assert app.exists() == (fault == "env")
        assert original.exists() and (folder / "data-0").read_bytes() == b"saved"
        if not app.exists():
            # Restore the missing member files before explicitly retrying.
            shutil.copytree(original, app)
        config.write_bytes(b"current")
    success = fault in {"valid", "env", "root_env", "root", "cross"}
    with nullcontext() if success else pytest.raises(m.Stop):
        m.package_rollback(app, {}, {}, pins, record, points.append)
    if success:
        assert points == [record, None]
        assert json.loads(record.read_bytes())["stage"] == "rolled_back"
        m.package_files(app, data["old"])
        if fault in {"env", "root_env"}:
            assert config.read_bytes() == b"current"
    else:
        assert record.read_bytes() == before and not points
        assert app.exists() == (fault != "missing")
        assert original.exists()


@windows
@pytest.mark.parametrize("name", ["execution.lock", "task-registry.sqlite"])
def test_busy_shared_data(tmp_path, name):
    state = tmp_path / ".replicator"
    state.mkdir()
    (state / name).touch()
    with (state / name).open("rb"), pytest.raises(m.Stop):
        m.stopped_data([tmp_path])
    m.stopped_data([state])


@pytest.mark.parametrize("fault", ["before", "after", "interrupt", "success"])
def test_managed_switch_boundaries(package, monkeypatch, fault):
    app, pins = package
    tools = app.parent / "tools"
    tools.mkdir()
    monkeypatch.setattr(m, "ROOT", tools)
    monkeypatch.setattr(m, "idle", lambda *args: None)
    monkeypatch.setattr(m, "check_access", lambda *a, **k: None)
    monkeypatch.setattr(m, "protect", lambda *a: None)
    monkeypatch.setattr(m, "install_wheel", lambda *a: None)
    monkeypatch.delenv("REPLICATOR_OFFLINE_CACHE", raising=False)
    monkeypatch.setenv("UV_CACHE_DIR", "unused")
    monkeypatch.setenv("UV_OFFLINE", "1")
    (app / ".venv").mkdir()
    (app / ".env").write_bytes(b"private")
    monkeypatch.setattr(m, "acl", lambda *a: "unchanged")
    for name in pins["managed"]:
        shutil.copyfile(app / name, tools / name)
    calls = []
    original = m.deploy

    def attempt(path, pins):
        calls.append(path)
        if fault == "before" or fault == "after" and path == app:
            raise m.Stop("dependencies")
        if fault == "interrupt" and path == app:
            raise KeyboardInterrupt
        original(path, pins)

    monkeypatch.setattr(m, "deploy", attempt)
    points = []
    status = {}
    opt = dict(backup=str(app.parent / "backup"), workspaces=[], states=[], empty=True)
    expected = KeyboardInterrupt if fault == "interrupt" else m.Stop
    with nullcontext() if fault == "success" else pytest.raises(expected):
        m.package_upgrade(app, opt, status, pins, points.append)
    data = json.loads(Path(status["record"]).read_bytes())
    assert (app / ".env").read_bytes() == b"private"
    if fault == "before":
        assert not points and data["stage"] == "preparing"
        m.package_files(app, pins)
    elif fault == "success":
        assert points[-1] is None and data["stage"] == "complete" and status["restart"]
    else:
        assert len(points) == 1 and data["stage"] == "installing" and len(calls) == 2
        m.package_files(points[0].parent / "original", pins)
        assert not status.get("restart")


@windows
def test_member_commands(tmp_path):
    # Use the real parameter blocks and private-process boundary without loading a bundle.
    launcher = (ROOT / "scripts/start_windows.ps1").read_text("utf8")
    shared = (ROOT / "scripts/maintenance-entry.ps1").read_text("utf8")
    (tmp_path / "bind.ps1").write_text(
        launcher.split("try {", 1)[0]
        + """
$env:REPLICATOR_BUNDLE='fixture'
$env:OP=$Action
$env:OLD=$PreviousPins
$env:PUBLISHER=$Publishers['test']
& pwsh -NoProfile -File "$PSScriptRoot/capture.ps1" @Arguments
exit $LASTEXITCODE
""",
        encoding="utf8",
    )
    (tmp_path / "capture.ps1").write_text(
        "$tokens=$args;$operation=$env:OP;$uv=$null\n"
        + shared.split("try {\n    if ($env:REPLICATOR_BUNDLE)", 1)[0]
        + "\n$params.old=$env:OLD;$params.publisher=$env:PUBLISHER;$params|ConvertTo-Json",
        encoding="utf8",
    )
    doc = (ROOT / "docs/CI-CD.md").read_text("utf8")
    for action in ("install", "upgrade"):
        command = "& $launcher @verified -Action " + action
        command += doc.split(command, 1)[1].split(chr(96), 1)[0]
        for mode in (
            ["single", "multiple", "missing"] if action == "upgrade" else ["single", "missing"]
        ):
            prefix = """
$launcher='./bind.ps1'
$verified=@{Pins='p';Files='f';Tools='t';PreviousPins='old';Publishers=@{test='publisher'}}
$trusted=@{tag='v0.1.13';target='a'*40}
$app='my app';$backup='backup';$workspace='work one';$state='state one'
"""
            if mode == "multiple":
                prefix += "$workspace=@('work one','two');$state=@('state one','second')\n"
                command += " -Overwrite"
            if mode == "missing":
                command = command.replace("-ExpectedCommit $trusted.target", "")
            result = subprocess.run(
                ["pwsh", "-NoProfile", "-Command", prefix + command + "\nexit $LASTEXITCODE"],
                cwd=tmp_path,
                capture_output=True,
            )
            if mode == "missing":
                assert result.returncode and b"PARAMETER_INVALID" in result.stderr
                continue
            assert result.returncode == 0, result.stderr
            data = json.loads(result.stdout)
            assert (data["commit"], data["tag"], data["old"], data["publisher"]) == (
                "a" * 40,
                "v0.1.13",
                "old",
                "publisher",
            )
            if action == "upgrade":
                multiple = mode == "multiple"
                assert data["overwrite"] == multiple
                assert data["workspaces"] == (["work one", "two"] if multiple else ["work one"])
                assert data["states"] == (["state one", "second"] if multiple else ["state one"])
