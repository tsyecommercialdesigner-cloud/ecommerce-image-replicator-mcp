"""Offline-capable Windows maintenance. Only use from a verified, separate checkout."""

import base64
import hashlib
import json
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ecommerce-image-replicator-mcp"
REPO = "tsyecommercialdesigner-cloud/" + PACKAGE
ORIGINS = {"https://github.com/" + REPO, "git@github.com:" + REPO}
PROBE = runpy.run_path(str(ROOT / "scripts/runtime_probe.py"))
SUPPORTED = {"0.1.7", "0.1.8", "0.1.9"}


KNOWN = {
    "0.1.7": "88ef28e76bdcd2cf7f3738e25e157ff7841a6cb3",
    "0.1.8": "4fc5cd50f3100727be0a56031892ee78e17a356b",
}


class Stop(Exception):
    """Only non-sensitive, operator-facing messages."""


class RegistryStop(Stop):
    def __init__(self, code, root, detail):
        self.code, self.root = code, root
        super().__init__(f"{code}，{detail}，请核实状态目录 {root}")


def require(ok: object, message: str) -> None:
    if not ok:
        raise Stop(message)


def invoke(*args, cwd=None, allowed=(0,), timeout=300) -> str:
    result = subprocess.run(
        list(map(str, args)),
        cwd=cwd,
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
    )
    require(
        result.returncode in allowed,
        f"{Path(args[0]).name} {args[1] if args[0] == 'uv' else ''} exit {result.returncode}",
    )
    return result.stdout.rstrip("\r\n")


def git(path: Path, *args: str) -> str:
    return invoke("git", "-C", path, *args)


def safe(path: Path) -> Path:
    require(
        path.is_absolute() and ".." not in path.parts and path != Path(path.anchor),
        "请使用非根目录绝对路径",
    )
    for p in [*reversed(path.parents), path]:
        require(not p.is_symlink() and not p.is_junction(), "请核对链接或挂载目录")
    require(path.resolve() == path, "目录解析不一致")
    return path


def directory(raw: str) -> Path:
    p = safe(Path(raw))
    require(p.is_dir(), "目录不存在，请核实路径")
    return p


def separate(a: Path, b: Path) -> bool:
    return not a.is_relative_to(b) and not b.is_relative_to(a)


def origin(project: Path) -> None:
    require(
        (project / ".git").is_dir()
        and Path(git(project, "rev-parse", "--show-toplevel")) == project,
        "请使用独立 Git 克隆",
    )
    url = git(project, "remote", "get-url", "origin").rstrip("/").removesuffix(".git")
    require(url in ORIGINS, "请核对官方 origin")


def clean(project: Path) -> None:
    git(project, "diff", "--cached", "--quiet", "HEAD", "--")
    require(
        not git(
            project,
            "ls-files",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            ".",
            ":(exclude).replicator",
        ),
        "存在未跟踪文件，请先保存",
    )
    changes = set(filter(None, git(project, "diff", "--name-only", "-z", "--").split("\0")))
    flagged = {}
    for row in filter(None, git(project, "ls-files", "-v", "--stage", "-z").split("\0")):
        header, name = row.split("\t", 1)
        flag, mode, oid, stage = header.split()
        if flag.islower() or flag == "S":
            require(stage == "0" and mode in {"100644", "100755"}, "特殊索引条目无法核实")
            flagged[name] = oid
    for name in changes | flagged.keys():
        p = safe(project / name)
        if name in flagged:
            require(p.is_file(), "特殊索引路径缺失")
            if git(project, "hash-object", "--no-filters", "--", name) == flagged[name]:
                require(name not in changes, "文件模式或索引不一致")
                continue
        require(
            p.is_file()
            and not p.is_symlink()
            and p.suffix.lower()
            in {".md", ".txt", ".py", ".toml", ".json", ".yaml", ".yml", ".ps1"},
            "存在本地改动",
        )
        old = subprocess.check_output(["git", "-C", project, "show", "HEAD:" + name], timeout=30)
        new = p.read_bytes()
        require(
            b"\0" not in old + new
            and old != new
            and old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n"),
            "请先保存真实改动",
        )
        print("仅发现文本行尾差异，仍需通过 Git 安全切换检查")


def project_version(project: Path, sha: str) -> str:
    require(re.fullmatch("[0-9a-f]{40}", sha), "请核对发布 SHA")
    pkg = tomllib.loads(git(project, "show", sha + ":pyproject.toml"))["project"]
    require(pkg["name"] == PACKAGE and pkg["version"] in SUPPORTED, "不支持该项目或版本")
    lock = tomllib.loads(git(project, "show", sha + ":uv.lock"))
    require(
        [item["version"] for item in lock["package"] if item["name"] == PACKAGE]
        == [pkg["version"]],
        "目标锁版本不符",
    )
    return pkg["version"]


def verify_tag(project: Path, tag: str, sha: str, fetch=False) -> None:
    require(
        tag in {"v" + v for v in SUPPORTED} and re.fullmatch("[0-9a-f]{40}", sha),
        "请核对版本和完整 SHA",
    )
    ref = "refs/tags/" + tag
    if not git(project, "tag", "--list", tag):
        if not fetch:
            return
        git(project, "fetch", "--no-tags", "origin", ref + ":" + ref)
    require(
        git(project, "rev-parse", ref + "^{commit}") == sha
        and project_version(project, sha) == tag[1:],
        "发布标签或 SHA 冲突",
    )


@contextmanager
def exclusive(project: Path):
    import msvcrt

    with safe(project / ".git" / "replicator-maintenance.lock").open("a+b") as stream:
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as e:
            raise Stop("另一个维护任务正在执行") from e
        yield


def idle(project: Path) -> None:
    # Include system interpreters reached via the Windows venv launcher.
    script = r"""
$ErrorActionPreference='Stop'
$dir=$env:REPLICATOR_CHECK_ROOT
$prefix="$dir\.venv\"
$matchDir=[regex]::Escape($dir)+'(?=[\\/"\s]|$)'
$filter="Name LIKE 'python%' OR Name='uv.exe' OR Name LIKE 'ecommerce-image-replicator%'"
foreach($p in Get-CimInstance Win32_Process -Filter $filter){
    $cmd=$p.CommandLine -replace '/','\'
    if(($p.ExecutablePath -and $p.ExecutablePath.StartsWith($prefix,'OrdinalIgnoreCase')) -or
       ($cmd -match $matchDir -and
        $cmd -match 'image_replicator|ecommerce-image-replicator|\\\.venv\\')){
        $p.ProcessId
    }
}
"""
    os.environ["REPLICATOR_CHECK_ROOT"] = str(project)
    busy = invoke("pwsh", "-NoProfile", "-NonInteractive", "-Command", script, timeout=45)
    require(
        not busy,
        "请先停止关联 Host，PID " + " ".join(line for line in busy.split() if line.isdecimal()),
    )
    # Exclusive access probes also catch external processes whose command line
    # doesn't identify the installation.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    venv = safe(project / ".venv")
    if not venv.exists():
        return  # recovery after relocation
    for root, dirs, files in venv.walk(on_error=raise_io):
        for name in dirs + files:
            p = root / name
            require(not p.is_symlink() and not p.is_junction(), "环境含链接")
        for name in files:
            p = root / name
            if p.suffix.lower() in {".pyd", ".dll", ".exe"}:
                handle = create(str(p), 0xC0000000, 0, None, 3, 0, None)
                require(handle != wintypes.HANDLE(-1).value, "原生文件占用或不可写，请关闭关联进程")
                kernel.CloseHandle(handle)


def raise_io(exc: OSError) -> None:
    raise exc


def digest(p: Path) -> str:
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def acl(p: Path) -> str:
    import ctypes
    from ctypes import wintypes as w

    api = ctypes.WinDLL("advapi32", use_last_error=True)
    size = w.DWORD()
    api.GetFileSecurityW(str(p), 7, None, 0, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    if not api.GetFileSecurityW(str(p), 7, buf, size, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    out = w.LPWSTR()
    if not api.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        buf, 1, 7, ctypes.byref(out), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return str(out.value)
    finally:
        ctypes.windll.kernel32.LocalFree(out)


def protect(path: Path) -> None:
    sid = invoke(
        "pwsh",
        "-NoProfile",
        "-Command",
        "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value",
    )
    require(re.fullmatch(r"S-1-[0-9-]+", sid), "用户身份不可用")
    invoke(
        "icacls",
        path,
        "/inheritance:r",
        "/grant:r",
        f"*{sid}:(OI)(CI)F",
        "*S-1-5-18:(OI)(CI)F",
        "*S-1-5-32-544:(OI)(CI)F",
    )
    os.environ["REPLICATOR_ACL_ROOT"] = str(path)
    invoke(
        "pwsh",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        r"""
$ErrorActionPreference='Stop'
$path=$env:REPLICATOR_ACL_ROOT
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$allowed=@($sid,'S-1-5-18','S-1-5-32-544')
$acl=Get-Acl -LiteralPath $path
$rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
if(!$acl.AreAccessRulesProtected){exit 2}
foreach($rule in $rules){
    $id=$rule.IdentityReference.Value
    if($id -notin $allowed -and $id -ne 'S-1-3-4'){exit 3}
    if($rule.AccessControlType -ne 'Allow' -or $rule.FileSystemRights -ne 'FullControl' -or
       [int]$rule.InheritanceFlags -ne 3){exit 4}
}
foreach($id in $allowed){if($id -notin $rules.IdentityReference.Value){exit 5}}
if($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $allowed){exit 6}
""",
    )


def inventory(root: Path, permissions=True) -> dict:
    safe(root)
    result = {}

    def visit(p):
        require(not p.is_symlink() and not p.is_junction(), "数据包含链接")
        info = p.stat(follow_symlinks=False)
        require(not getattr(info, "st_file_attributes", 0) & 1024, "数据含重解析点")
        result[str(p.relative_to(root))] = [
            None if p.is_dir() else [info.st_size, digest(p)],
            acl(p) if permissions else None,
        ]

    visit(root)
    if root.is_dir():
        for folder, dirs, files in root.walk(on_error=raise_io):
            for name in dirs + files:
                visit(folder / name)
    return result


def bindings(folder: Path) -> set[Path]:
    """Read a stopped registry only through a private copy."""
    db = safe(folder / "task-registry.sqlite")
    logs = [safe(folder / (db.name + suffix)) for suffix in ("-wal", "-shm", "-journal")]
    if any(p.exists() for p in logs):
        raise Stop("REGISTRY_WAL_INVALID")
    if not db.exists():
        return set()
    require(db.is_file() and db.stat().st_size > 0, "注册表为空或不可用")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / db.name
        shutil.copyfile(db, copy)
        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "注册表损坏")
            columns = [
                (r[1], r[2].upper(), r[3], r[5]) for r in conn.execute("PRAGMA table_info(records)")
            ]
            require(
                columns == [("kind", "TEXT", 1, 1), ("key", "TEXT", 1, 2), ("value", "TEXT", 1, 0)],
                "注册表结构异常",
            )
            workspaces = set()
            for kind, key, raw in conn.execute("SELECT kind,key,value FROM records"):
                row = json.loads(raw)
                canonical = json.dumps(
                    row, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                require(
                    kind == "binding"
                    and isinstance(row, dict)
                    and set(row) == {"workspace", "thread_id"}
                    and isinstance(row["thread_id"], str)
                    and row["thread_id"].strip()
                    and isinstance(row["workspace"], str)
                    and raw == canonical
                    and key == "run_" + hashlib.sha256(canonical.encode()).hexdigest(),
                    "任务绑定无效",
                )
                workspaces.add(directory(row["workspace"]))
            return workspaces


def sources(project: Path, backup: Path, workspaces: list, states: list, empty: bool) -> list[Path]:
    require(bool(workspaces) != empty, "请列出全部工作区或显式声明无工作区")
    work = set()
    for i, item in enumerate(workspaces, 1):
        require(Path(item).is_dir(), f"请核对第 {i} 个工作区目录")
        work.add(directory(item))
    for i, item in enumerate(states, 1):
        require((Path(item) / ".replicator").is_dir(), f"请核对第 {i} 个状态目录")
    locations = {directory(s) / ".replicator": f"external-{i}" for i, s in enumerate(states, 1)}
    state = set(locations)
    require(all(safe(p).is_dir() for p in state), "状态目录缺失")
    default = safe(project / ".replicator")
    if default.exists():
        require(default.is_dir(), "状态目录异常")
        state.add(default)
        locations[default] = "default"
    roots = []
    for p in sorted(work | state, key=lambda p: (len(p.parts), str(p))):
        require(
            separate(p, backup) and separate(p, ROOT) and (p == default or separate(p, project)),
            "数据、工具、安装或备份路径重叠",
        )
        if not any(p.is_relative_to(parent) for parent in roots):
            roots.append(p)
    for p, label in locations.items():
        try:
            if not bindings(p) <= work:
                raise RegistryStop("WORKSPACE_BINDING_MISSING", label, "存在遗漏的已绑定工作区")

            if empty:
                allowed = {"task-registry.sqlite"}

                require(
                    all(item.name in allowed for item in p.iterdir()),
                    "有固定日志或其他任务痕迹，不能声明空安装",
                )
        except (Stop, OSError, sqlite3.Error, ValueError, TypeError, RecursionError) as exc:
            detail = str(exc) if isinstance(exc, Stop) else "注册表不可读取或内容异常"
            if isinstance(exc, RegistryStop):
                raise
            code = (
                "REGISTRY_WAL_INVALID" if detail == "REGISTRY_WAL_INVALID" else "REGISTRY_INVALID"
            )
            raise RegistryStop(code, label, detail) from exc
    env = safe(project / ".env")
    if env.exists():
        require(env.is_file(), "配置路径异常")
        roots.append(env)
    return roots


def snapshot(roots: list[Path]) -> dict:
    return {str(p): inventory(p) for p in roots}


def payload(entries: dict) -> dict:
    return {key: value[0] for key, value in entries.items()}


def validate_backup(folder: Path, manifest: dict) -> None:
    for index, entries in enumerate(manifest.values()):
        dest = folder / f"data-{index}"
        require(payload(inventory(dest, False)) == payload(entries), "备份内容不一致")


def backup_data(parent: Path, roots: list[Path]) -> tuple[Path, dict]:
    before = snapshot(roots)
    size = sum(item[0][0] for entries in before.values() for item in entries.values() if item[0])
    parent.mkdir(parents=True, exist_ok=True)
    require(shutil.disk_usage(parent).free > size, "备份空间不足")
    folder = parent / ("replicator-" + uuid.uuid4().hex)
    folder.mkdir()
    protect(folder)
    for i, src in enumerate(roots):
        dest = folder / f"data-{i}"
        if src.is_file():
            shutil.copyfile(src, dest)
        else:
            invoke(
                "robocopy",
                src,
                dest,
                "/E",
                "/COPY:DAT",
                "/DCOPY:DAT",
                "/XJ",
                "/R:1",
                "/W:1",
                "/NFL",
                "/NDL",
                allowed=range(8),
                timeout=3600,
            )
    validate_backup(folder, before)
    require(snapshot(roots) == before, "备份期间数据变化")
    return folder, before


def verify_environment(project: Path, sha: str, expected: str) -> None:
    """Check dependencies before starting an isolated stdio discovery."""
    require(
        git(project, "rev-parse", "HEAD") == sha and project_version(project, sha) == expected,
        "目标提交或版本不一致",
    )
    python = safe(project / ".venv" / "Scripts" / "python.exe")
    require(python.is_file(), "缺少目标解释器")
    invoke("uv", "sync", "--locked", "--no-dev", "--check", cwd=project)
    invoke("uv", "pip", "check", "--python", python, cwd=project)
    check = """import pathlib,sys,importlib.util,importlib.metadata
root=pathlib.Path(sys.argv[1])
if pathlib.Path(sys.prefix)!=root/'.venv' or pathlib.Path(
    importlib.util.find_spec('image_replicator').origin
).resolve().parent!=root/'src'/'image_replicator':
    sys.exit(2)
print(importlib.metadata.version(sys.argv[2]))
"""
    require(
        invoke(python, "-I", "-B", "-c", check, project, PACKAGE, cwd=project) == expected,
        "安装版本与发布目标不一致",
    )
    with tempfile.TemporaryDirectory() as temp:
        report = probe_result(
            python,
            Path(temp),
            "smoke.py",
            "--project-root",
            temp,
            "--expected-version",
            expected,
            "--proxy-mode",
            proxy_mode(),
        )
        require(
            report
            == dict(
                status="passed",
                version=expected,
                runtime="files+png+jpeg+ca+http",
                tools=12,
                resources=1,
                prompts=1,
                provider_requests=0,
            ),
            "PROBE_INVALID",
        )


def atomic(p: Path, data: dict) -> None:
    safe(p)
    tmp = p.with_name(uuid.uuid4().hex + ".tmp")
    with tmp.open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(p)


def check_switch(project: Path, sha: str, tree_repo: Path | None = None) -> None:
    clean(project)
    files = git(tree_repo or project, "ls-tree", "-r", "--name-only", "-z", sha).split("\0")
    target = {Path(f) for f in files if f}
    require(
        not any(f.parts[0].lower() in {".venv", ".env", ".replicator"} for f in target),
        "目标包含受保护路径",
    )
    ignored = git(
        project,
        "ls-files",
        "-z",
        "--others",
        "--ignored",
        "--exclude-standard",
        "--directory",
        "--no-empty-directory",
    ).split("\0")
    for f in filter(None, ignored):
        if Path(f).parts[0].lower() in {".venv", ".env", ".replicator"}:
            continue
        require(all(separate(Path(f), t) for t in target), "切换会覆盖忽略文件")


def proxy_mode():
    return os.environ.get("REPLICATOR_PROBE_MODE", "environment")


def probe_result(python, cwd, script, *args):
    try:
        result = subprocess.run(
            [python, "-I", "-B", ROOT / "scripts" / script, *args],
            cwd=cwd,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=90,
        )
        report = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise Stop("PROBE_TIMEOUT") from None
    except (UnicodeError, ValueError):
        raise Stop("PROBE_INVALID") from None
    require(isinstance(report, dict), "PROBE_INVALID")
    if result.returncode:
        code = report.get("code")
        raise Stop(code if isinstance(code, str) and code in PROBE["HINTS"] else "PROBE_INVALID")
    return report


def execute(options: dict, progress: dict) -> None:
    """Maintain one validated installation, preserving the original environment."""
    require(os.name == "nt" and sys.version_info[:2] == (3, 12), "需要 Windows 和 Python 3.12")
    for key in list(os.environ):
        if key.startswith(("GIT_", "UV_", "PYTHON")) and key not in {
            "UV_OFFLINE",
            "UV_CACHE_DIR",
            "UV_HTTP_RETRIES",
            "UV_CONCURRENT_DOWNLOADS",
        }:
            os.environ.pop(key)
    os.environ.update(UV_LINK_MODE="copy", GIT_TERMINAL_PROMPT="0")
    mode = options.get("proxy_mode", "environment")
    require(mode in {"environment", "direct"}, "PROXY_INVALID")
    os.environ["REPLICATOR_PROBE_MODE"] = mode
    invoke("uv", "--version")
    if not Path(options["project"]).is_dir():
        raise Stop("PROJECT_NOT_FOUND")
    project = directory(options["project"])
    require(separate(ROOT, project), "请从独立工具副本运行")
    origin(ROOT)
    clean(ROOT)
    origin(project)
    safe(project / ".git")
    with exclusive(project):
        maintain(project, options, progress)


def load_record(project: Path, record: Path, head: str) -> dict:
    """Accept only this installation's upgrade, with its saved environment still present."""
    try:
        data = json.loads(record.read_text("utf8"))
        require(
            record.name == "record.json"
            and re.fullmatch(r"replicator-[0-9a-f]{32}", record.parent.name)
            and data["project"] == str(project)
            and data["backup"] == str(record.parent)
            and data["source"] in KNOWN.values()
            and data["target"] == head
            and data["stage"] in {"switching", "installing", "validating", "complete"}
            and isinstance(data["workspaces"], list)
            and isinstance(data["states"], list)
            and data["saved_env"] == str(project / ".git" / record.parent.name / "environment"),
            "RECORD_INVALID",
        )
        require(safe(Path(data["saved_env"]) / "Scripts/python.exe").is_file(), "OLD_ENV_MISSING")
        return data
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise Stop("RECORD_INVALID") from exc


def maintain(project: Path, opt: dict, status: dict) -> None:
    """Back up on either path. A rollback never copies an old workspace over current data."""
    rollback = opt["action"] == "rollback"
    status["stage"] = "检查服务和文件占用"
    idle(project)
    status["stage"] = "核对安装和发布目标"
    clean(project)
    head = git(project, "rev-parse", "HEAD")
    tool = git(ROOT, "rev-parse", "HEAD")
    require(git(ROOT, "tag", "--list", "v0.1.9"), "工具缺少发布标签")
    verify_tag(ROOT, "v0.1.9", tool)
    version = project_version(project, head)
    require(head == KNOWN.get(version, tool), "安装提交与发布不符")
    work = list(opt["workspaces"])
    states = list(opt["states"])
    env = safe(project / ".venv")
    if rollback:
        status["stage"] = "核对原升级记录"
        record = safe(Path(opt["record"]))
        data = load_record(project, record, head)
        require(head == tool, "RECORD_INVALID")
        backup = record.parent.parent
        work = list(dict.fromkeys(data["workspaces"] + work))
        states = list(dict.fromkeys(data["states"] + states))
        sha = data["source"]
        tag = "v" + project_version(project, sha)
        saved = Path(data["saved_env"])
    else:
        sha, tag = opt["commit"], opt["tag"]
        require(sha == tool and tag == "v0.1.9" and version in KNOWN, "请核对源版本及目标 SHA")
        require((env / "Scripts/python.exe").is_file(), "原虚拟环境不完整")
        backup = safe(Path(opt["backup"]))
    verify_tag(project, tag, sha)
    require(separate(backup, project) and separate(backup, ROOT), "备份位置不安全")
    status["stage"] = "核对工作区和状态目录"
    roots = sources(project, backup, work, states, not work if rollback else opt["empty"])
    check_switch(project, sha, tree_repo=project if rollback else ROOT)
    status["stage"] = "核对备份和安装空间"
    size = sum(p.stat().st_size for p in env.rglob("*") if p.is_file())
    require(shutil.disk_usage(project).free > size, "请为新环境预留空间")
    status["stage"] = "复制并核对备份"
    folder, manifest = backup_data(backup, roots)
    status.update(backup_verified=True, backup=str(folder))
    if not rollback:
        record = folder / "record.json"
        saved = project / ".git" / folder.name / "environment"
        data = dict(
            project=str(project),
            source=head,
            target=sha,
            saved_env=str(saved),
            backup=str(folder),
            workspaces=work,
            states=states,
            files=manifest,
        )
    else:
        data["rollback_backup"] = str(folder)
        data["rollback_files"] = manifest

    def save(stage: str) -> None:
        data["stage"] = stage
        atomic(record, data)

    status["stage"] = "核对目标标签"
    verify_tag(project, tag, sha, True)
    require(snapshot(roots) == manifest, "备份后数据变化")
    status["stage"] = "保留当前环境"
    destination = project / ".git" / folder.name
    destination.mkdir()
    retained = destination / "environment"
    if not rollback:
        save("prepared")
    previous_stage = data["stage"]
    status["record"] = str(record)
    if env.exists():
        env.rename(retained)
    try:
        status["stage"] = "切换程序"
        save("rolling_back" if rollback else "switching")
        status["switched"] = "unknown"
        git(project, "switch", "--detach", "--no-overwrite-ignore", sha)
    except Exception:
        if git(project, "rev-parse", "HEAD") == head and not env.exists():
            if retained.exists():
                retained.rename(env)
            status["switched"] = False
            save(previous_stage if rollback else "stopped")
        raise
    status["switched"] = True
    if rollback:
        status["stage"] = "恢复原环境"
        saved.rename(env)
        # A checkout changes the editable project's build timestamps. Refresh only
        # this distribution, then verify the restored dependencies against the lock.
        status["stage"] = "刷新原项目安装"
        invoke(
            "uv",
            "pip",
            "install",
            "--no-deps",
            "--python",
            env / "Scripts/python.exe",
            "--editable",
            ".",
            cwd=project,
        )
    else:
        status["stage"] = "按锁安装依赖"
        save("installing")
        invoke("uv", "sync", "--locked", "--no-dev", "--python", "3.12", cwd=project, timeout=1200)
        save("validating")
    status["stage"] = "核对目标版本、依赖和 MCP"
    verify_environment(project, sha, tag[1:])
    status["stage"] = "确认业务数据保留"
    require(snapshot(roots) == manifest, "数据或权限发生变化，请保留备份并核查")
    save("rolled_back" if rollback else "complete")
    print(
        json.dumps(
            dict(
                status="passed",
                source=head,
                source_version=version,
                target=sha,
                version=tag[1:],
                backup=str(folder),
                record=str(record),
                checks="backup, lock, dependencies, version, stdio, retention",
                next="重启 Host 后只读查询原任务",
            ),
            ensure_ascii=False,
        )
    )


def main() -> int:
    status = dict(stage="入口预检", backup_verified=False, switched=False)
    try:
        options = json.loads(base64.b64decode(sys.argv[1], validate=True))
        status["action"] = options["action"]
        execute(options, status)
    except Exception as exc:
        detail = str(exc) if isinstance(exc, Stop) else ""
        code = detail if detail in PROBE["HINTS"] else "MAINTENANCE_FAILED"
        if isinstance(exc, RegistryStop):
            code = exc.code
            status["state_root"] = exc.root
        elif isinstance(exc, subprocess.TimeoutExpired):
            code = "PROBE_TIMEOUT"
        hint = PROBE["HINTS"][code]
        if detail.startswith(("请核对第 ", "请先停止关联 Host", "原生文件占用", "另一个维护任务")):
            hint = detail + "。"
        if status["switched"] is True and status.get("action") == "upgrade":
            if detail == "安装版本与发布目标不一致":
                hint = (
                    "安装版本与目标发布版本不一致，请保持 MCP 停止运行，按照本次升级记录执行回滚。"
                )
            else:
                hint += "保持停服，使用返回的 record 路径执行 rollback.ps1 -Record。"
        elif status["switched"] or code in ("RECORD_INVALID", "OLD_ENV_MISSING"):
            hint += "保持停服，保留备份和环境，联系维护者恢复。"
        else:
            hint += "未切换，排除故障后重试。"
        stream = sys.stdout if sys.argv[2:] == ["--entry"] else sys.stderr
        print(json.dumps(dict(status, code=code, recovery=hint), ensure_ascii=False), file=stream)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
