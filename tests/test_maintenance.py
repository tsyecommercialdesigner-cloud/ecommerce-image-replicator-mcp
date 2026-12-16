"""Offline Windows maintenance regressions; all mutations stay in pytest's sandbox."""

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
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

    invoke("PROJECT_NOT_FOUND")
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
    with pytest.raises(m.Stop, match="OLD_ENV_MISSING"):
        m.load_record(repo, record, target)
    saved.with_suffix(".off").rename(saved)
    (workspace / "receipt").write_bytes(b"pending")
    m.maintain(repo, dict(action="rollback", record=str(record), workspaces=[], states=[]), {})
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
    [".env.local", ".env.backup", "auth.local.json", ".env.example", "filled", "normal.json"],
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
