"""Offline-capable Windows maintenance. Only use from a verified, separate checkout."""

import base64
import csv
import hashlib
import importlib.util
import json
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ecommerce-image-replicator-mcp"
REPO = "tsyecommercialdesigner-cloud/" + PACKAGE
ORIGINS = {"https://github.com/" + REPO, "git@github.com:" + REPO}


class Stop(Exception):
    """Only non-sensitive, operator-facing messages."""


class RegistryStop(Stop):
    def __init__(self, code, root, detail):
        self.code, self.root = code, root
        super().__init__(f"{code}，{detail}，请核实状态目录 {root}")


def require(ok: object, message: str) -> None:
    if not ok:
        raise Stop(message)


def invoke(*args, cwd=None, allowed=(0,), timeout=300, env=None) -> str:
    if args[0] == "uv":
        args = (os.environ.get("REPLICATOR_UV", "uv"), *args[1:])
    result = subprocess.run(
        list(map(str, args)),
        env=env,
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
    return invoke("git", "-c", "core.longpaths=true", "-C", path, *args)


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


# The CLI must validate the tool checkout before executing any companion module.
if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith(("GIT_", "UV_", "PYTHON")) and key not in {
            "UV_OFFLINE",
            "UV_CACHE_DIR",
            "UV_HTTP_RETRIES",
            "UV_CONCURRENT_DOWNLOADS",
        }:
            os.environ.pop(key)
    os.environ.update(UV_LINK_MODE="copy", GIT_TERMINAL_PROMPT="0")
    try:
        if os.environ.get("REPLICATOR_BUNDLE"):
            require(
                Path(os.environ["REPLICATOR_BUNDLE"]) == ROOT
                and Path(sys.executable) == ROOT / "private/python/python.exe",
                "工具来源",
            )
            os.environ.update(
                UV_PYTHON_DOWNLOADS="never",
                UV_NO_CONFIG="1",
                GIT_ALLOW_PROTOCOL="file",
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0="core.autocrlf",
                GIT_CONFIG_VALUE_0="true",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL=os.devnull,
            )
            os.environ["PATH"] = os.pathsep.join(
                [
                    str(ROOT / "private/pwsh"),
                    str(ROOT / "private/git/cmd"),
                    str(Path(os.environ["SystemRoot"]) / "System32"),
                ]
            )
        else:
            origin(ROOT)
            clean(ROOT)
            git(
                ROOT,
                "ls-files",
                "--error-unmatch",
                "--",
                "scripts/runtime_probe.py",
                "scripts/check_secrets.py",
                "scripts/verify_release.py",
                "scripts/maintenance.py",
                "scripts/smoke.py",
                "scripts/verify_upgrade.py",
                "scripts/maintenance-entry.ps1",
                "scripts/upgrade.ps1",
                "scripts/install.ps1",
                "scripts/diagnose.ps1",
                "scripts/uninstall.ps1",
                "scripts/rollback.ps1",
                "pyproject.toml",
                "uv.lock",
            )
    except (Stop, OSError, subprocess.SubprocessError):
        print(
            json.dumps(
                dict(
                    code="TOOL_SOURCE_INVALID",
                    stage="工具来源",
                    switched=False,
                    backup_verified=False,
                    recovery="请重新取得同一固定提交的干净工具副本。",
                )
            ),
            file=sys.stdout if sys.argv[2:] == ["--entry"] else sys.stderr,
        )
        sys.exit(1)


PROBE = runpy.run_path(str(ROOT / "scripts/runtime_probe.py"))
RELEASE = runpy.run_path(str(ROOT / "scripts/verify_release.py"))
SECRETS = runpy.run_path(str(ROOT / "scripts/check_secrets.py"))
# Upgrade origins do not grant exemptions from release verification.
KNOWN = {
    **RELEASE["HISTORY"],
    "0.1.10": "54c3dd1cb6c0ea5806cfc4ac8fc66d8fd2777538",
    "0.1.12": "aeaf8605df10fcab3120b237ee423f59934116bd",
    "0.1.11": "8d63383d87fb224fcfce98e51eb7853dea9cfee2",
    "0.1.13": "2596b76605d7dc190064d36a86ef45c2e7e96127",
    "0.1.14": "23db390215679d615adb6685834c6b4dad9ace51",
    "0.1.15": "f071500a3bdc7698e78f0dfd1680af26f163c8f6",
}
SUPPORTED = set(KNOWN) | {
    tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
}


def require_source(version, sha):
    require(KNOWN.get(version) == sha, "请核对原版本及正式提交")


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
        raise Stop("缺少本地标签，请核实固定版本材料")
    require(
        git(project, "rev-parse", ref + "^{commit}") == sha
        and project_version(project, sha) == tag[1:],
        "发布标签或 SHA 冲突",
    )


@contextmanager
def exclusive(project: Path, record=None, *, status=None):
    """One Windows byte lock per installation, including a missing project."""
    import msvcrt
    from contextlib import ExitStack

    directory = project.parent
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()
    with ExitStack() as stack:

        def acquire(path):
            h = stack.enter_context(safe(path).open("a+b"))
            h.seek(0)
            try:
                msvcrt.locking(h.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise Stop("另一个维护任务正在执行") from exc
            return h

        handle = acquire(directory / (key + ".lock"))
        if (project / ".git").is_dir() and not os.environ.get("REPLICATOR_BUNDLE"):
            acquire(project / ".git" / "replicator-maintenance.lock")
        handle.seek(0)
        pending = handle.read().decode()
        if pending and Path(pending) != record:
            if status is not None:
                status.update(stage="本次维护未开始", previous=pending_info(project, Path(pending)))
            raise Stop("PENDING")

        def point(to):
            handle.seek(0)
            handle.truncate()
            if to:
                handle.write(str(to).encode())
            handle.flush()

        try:
            yield point
        finally:
            if not handle.closed:
                handle.seek(0)
                if not handle.read():
                    handle.close()
                    # An empty lock has no recovery information.
                    try:
                        (directory / (key + ".lock")).unlink()
                    except OSError:
                        pass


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
    venv = safe(project / ".venv")
    if not venv.exists():
        return
    binaries = []
    for root, dirs, files in venv.walk(on_error=raise_io):
        for name in dirs + files:
            p = root / name
            require(not p.is_symlink() and not p.is_junction(), "环境含链接")
        binaries.extend(
            root / name for name in files if Path(name).suffix.lower() in {".pyd", ".dll", ".exe"}
        )
    check_access(binaries)


def check_access(files: list[Path], *, deleting: bool = False) -> None:
    """Probe existing Windows files without writing or deleting them."""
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
    access, share = (0x10000, 7) if deleting else (0xC0000000, 0)  # DELETE or exclusive R/W
    for p in files:
        if deleting:
            require(os.access(p, os.W_OK), "卸载路径含只读文件")
        handle = create(str(p), access, share, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            raise Stop(
                "卸载路径占用或不可删除" if deleting else "原生文件占用或不可写，请关闭关联进程"
            )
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


def backup_data(parent: Path, roots: list[Path], folder=None) -> tuple[Path, dict]:
    before = snapshot(roots)
    size = sum(item[0][0] for entries in before.values() for item in entries.values() if item[0])
    parent.mkdir(parents=True, exist_ok=True)
    require(shutil.disk_usage(parent).free > size, "备份空间不足")
    folder = folder or new_folder(parent)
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


def verify_environment(project: Path, sha: str, expected: str, checks=None) -> None:
    """Check dependencies before starting an isolated stdio discovery."""
    require(
        sha == "wheel"
        or (git(project, "rev-parse", "HEAD") == sha and project_version(project, sha) == expected),
        "目标提交或版本不一致",
    )
    if checks is not None:
        checks["dependencies"] = "异常"
    python = safe(project / ".venv" / "Scripts" / "python.exe")
    require(python.is_file(), "缺少目标解释器")
    if sha != "wheel":
        invoke("uv", "sync", "--locked", "--no-dev", "--check", cwd=project)
    else:
        invoke(
            "uv",
            "sync",
            "--locked",
            "--no-dev",
            "--no-install-project",
            "--inexact",
            "--check",
            "--python",
            python,
            cwd=project,
        )
    invoke("uv", "pip", "check", "--python", python, cwd=project)
    try:
        actual = invoke(
            python,
            "-I",
            "-B",
            ROOT / "scripts/verify_upgrade.py",
            project,
            sha,
            expected,
            cwd=project,
        )
    except Stop as exc:
        raise Stop("安装版本与发布目标不一致") from exc
    require(actual == expected, "安装版本与发布目标不一致")
    if checks is not None:
        checks.update(dependencies="通过", protocol="异常")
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

    if checks is not None:
        checks.update(protocol="通过", proxy=proxy_mode() + " 客户端初始化通过")


def atomic(p: Path, data: dict) -> None:
    safe(p)
    tmp = p.with_name(uuid.uuid4().hex + ".tmp")
    with tmp.open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(p)


def paths(project, *args):
    return set(filter(None, git(project, *args).split("\0")))


def private(name: str, content: bytes) -> bool:
    return SECRETS["private_path"](name) or SECRETS["private_content"](content)


def conflicts(names, targets):
    target = {Path(n.casefold()) for n in targets}
    parents = {p for t in target for p in t.parents}
    for n in names:
        item = Path(n.casefold())
        require(
            item not in parents and not target.intersection([item, *item.parents]),
            "切换会覆盖未跟踪或忽略文件",
        )


def changes(project, overwrite=False):
    diff = ("--no-renames", "--name-only", "-z", "HEAD", "--")
    staged = paths(project, "diff", "--cached", "--ita-invisible-in-index", *diff)
    # Intent-to-add shares the empty blob with a real staged empty file.
    require(
        staged == paths(project, "diff", "--cached", "--ita-visible-in-index", *diff),
        "存在特殊索引条目，请先处理 git add -N 的添加意向",
    )
    modified = paths(project, "diff", "--no-renames", "--name-only", "-z", "--")
    index = {}
    for line in paths(project, "ls-files", "-v", "--stage", "-z"):
        meta, name = line.split("\t", 1)
        flag, mode, oid, stage = meta.split()
        require(
            flag == "H" and stage == "0" and mode in {"100644", "100755"},
            "存在特殊索引或未合并文件",
        )
        index[name] = (mode, oid)
    require(len({n.casefold() for n in index}) == len(index), "索引路径冲突")
    result = {}
    unsafe = []
    for name in sorted(staged | modified):
        p = safe(project / name)
        require(not p.exists() or p.is_file(), "无法确认改动路径")
        mode, oid = index.get(name, (None, None))
        blob = (
            subprocess.check_output(["git", "-C", project, "cat-file", "blob", oid], timeout=30)
            if oid
            else None
        )
        disk = p.read_bytes() if p.exists() else None
        eol = (
            name not in staged
            and disk is not None
            and blob is not None
            and b"\0" not in disk + blob
            and disk != blob
            and disk.replace(b"\r\n", b"\n") == blob.replace(b"\r\n", b"\n")
        )
        require(
            not private(name, blob or b"") and not private(name, disk or b""),
            "含私有内容，先另行保存",
        )
        if not overwrite and not eol:
            unsafe.append(name)
        result[name] = (mode, blob, disk)
    require(not unsafe, "安全模式发现真实改动 " + ", ".join(unsafe) + "，请先保存")
    return result


def check_switch(project: Path, sha: str, tree_repo: Path | None = None, restore=()) -> None:
    tree = paths(tree_repo or project, "ls-tree", "-r", "--name-only", "-z", sha)
    require(
        len({p.casefold() for p in tree}) == len(tree) and not any(private(f, b"") for f in tree),
        "目标包含受保护路径",
    )
    require(not paths(project, "ls-files", "-u", "-z"), "未合并")
    require(
        not any(not row.startswith("H ") for row in paths(project, "ls-files", "-v", "-z")),
        "特殊索引",
    )
    for name in tree | set(restore):
        safe(project / name)
    for ignored in ([], ["--ignored"]):
        other = paths(
            project,
            "ls-files",
            "--others",
            "--exclude-standard",
            "-z",
            *ignored,
            "--",
            ".",
            ":(exclude).venv",
            ":(exclude).replicator",
        )
        conflicts(other, tree | set(restore))


def source_copy(folder, items):
    if not items:
        return None
    dest = folder / "source"
    dest.mkdir()
    rows = []
    for i, (name, (mode, blob, disk)) in enumerate(items.items()):
        row = dict(name=name, mode=mode)
        for layer, content in (("index", blob), ("disk", disk)):
            row[layer] = None
            if content is not None:
                (dest / f"{i}-{layer}").write_bytes(content)
                row[layer] = [len(content), hashlib.sha256(content).hexdigest()]
        rows.append(row)
    info = dict(id=hashlib.sha256(json.dumps(rows).encode()).hexdigest(), files=rows)
    require(read_copy(folder, info) == items, "源码备份不一致")
    return info


def read_copy(folder, info):
    if info is None:
        return {}
    rows = info["files"]
    require(
        rows and info["id"] == hashlib.sha256(json.dumps(rows).encode()).hexdigest(), "源码清单不符"
    )
    result = {}
    for i, row in enumerate(rows):
        name = row["name"]
        require(
            not Path(name).anchor and ".." not in Path(name).parts and name not in result,
            "RECORD_INVALID",
        )
        pair = []
        for layer in ("index", "disk"):
            content = None
            if row[layer] is not None:
                content = safe(folder / "source" / f"{i}-{layer}").read_bytes()
                require(
                    [len(content), hashlib.sha256(content).hexdigest()] == row[layer],
                    "源码备份损坏",
                )
            require(not private(name, content or b""), "RECORD_INVALID")
            pair.append(content)
        result[name] = (row["mode"], *pair)
    return result


def restore_copy(project, items):
    for name, (mode, blob, disk) in items.items():
        p = safe(project / name)
        if blob is None:
            git(project, "update-index", "--force-remove", "--", name)
        else:
            oid = (
                subprocess.check_output(
                    ["git", "-C", project, "hash-object", "-w", "--stdin"], input=blob, timeout=30
                )
                .decode()
                .strip()
            )
            git(project, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{name}")
        if disk is None:
            p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(disk)
    require(changes(project, True) == items, "源码恢复核对失败")


def exact(project, sha):
    require(git(project, "rev-parse", "HEAD") == sha and not changes(project), "切换结果不符")


def qualify(tag, sha):
    try:
        pins = Path(os.environ["REPLICATOR_RELEASE_RECORD"])
        folder = Path(os.environ["REPLICATOR_RELEASE_FILES"])
        require(pins.is_absolute() and folder.is_absolute(), "请指定绝对路径")
        return RELEASE["verify_local"](tag, sha, pins, folder)
    except Exception as exc:
        raise Stop("请核对正式发布的独立可信记录、固定版本与本地附件") from exc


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


def check_uv(options, status):
    uv = safe(Path(options["uv"]))
    require(uv.is_file(), "UV_INVALID")
    os.environ["REPLICATOR_UV"] = str(uv)
    version = invoke("uv", "--version").split()[1]
    status["uv_version"] = version
    require(
        re.fullmatch(r"\d+\.\d+\.\d+", version)
        and tuple(map(int, version.split("."))) >= (0, 12, 7),
        "UV_INVALID",
    )
    help_text = invoke("uv", "sync", "--help")
    required = {"--locked", "--no-dev", "--check", "--offline", "--python"}
    if options.get("action") == "upgrade":
        required.add("--dry-run")
    missing = sorted(flag for flag in required if flag not in help_text)
    if missing:
        status["missing_flags"] = missing
    require(not missing, "UV_INVALID")


def target_release(tag, sha):
    qualify(tag, sha)
    require(project_version(ROOT, sha) == tag[1:], "工具缺少目标版本")
    verify_tag(ROOT, tag, sha)


def finish(status, action, **values):
    status.update(values)
    status.update(
        status="passed", stage="完成", marker=status.get("marker", action.upper() + "_OK")
    )
    print(json.dumps(status, ensure_ascii=False))


@contextmanager
def installation_trial(status):
    trial = tempfile.TemporaryDirectory(prefix="eir-install-")
    try:
        # Windows TEMP may use a short user name. Canonicalize only our own trial.
        yield str(Path(trial.name).resolve())
    finally:
        # Windows may briefly hold the cloned directory after git exits.
        for attempt in range(5):
            try:
                trial.cleanup()
                break
            except OSError as exc:
                code = getattr(exc, "winerror", None)
                if code == 32 and attempt < 4:
                    time.sleep(0.1 * (attempt + 1))
                    continue
                reason = "解除占用" if code == 32 else "核对权限及路径"
                status["cleanup_warning"] = (
                    f"试装清理失败 ({type(exc).__name__} {code or exc.errno})，"
                    f"请{reason}后仅清理临时目录 {trial.name}"
                )
                break


def install(project, opt, status):
    tag, sha = opt["tag"], opt["commit"]
    status["stage"] = "核对首装目标"

    def empty():
        require(
            not project.exists() or (project.is_dir() and not any(project.iterdir())), "NOT_EMPTY"
        )

    empty()
    target_release(tag, sha)
    check_lock(ROOT, sha)
    project.parent.mkdir(parents=True, exist_ok=True)
    with installation_trial(status) as tmp:
        trial = Path(tmp) / "candidate"
        git(ROOT, "clone", "--no-local", "--no-checkout", ROOT, trial)
        git(trial, "switch", "--detach", sha)
        status.update(stage="准备首装依赖")
        trial_env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(Path(tmp) / "environment"))
        sync_env(trial, sys.executable, env=trial_env)
        with exclusive(project, status=status):
            empty()
            require(
                shutil.disk_usage(project.parent).free
                > sum(p.stat().st_size for p in Path(tmp).rglob("*") if p.is_file()),
                "安装空间不足",
            )
            status.update(stage="首次安装", switched="partial")
            git(ROOT, "clone", "--no-local", "--no-checkout", trial, project)
            git(project, "remote", "set-url", "origin", "https://github.com/" + REPO)
            git(project, "switch", "--detach", sha)
            exact(project, sha)
            sync_env(project, sys.executable, env=dict(os.environ, UV_OFFLINE="1"))
            verify_environment(project, sha, tag[1:])
            exact(project, sha)
            require(
                not (project / ".env").exists() and not (project / ".replicator").exists(),
                "请检查新安装数据",
            )
    finish(
        status,
        "install",
        version=tag,
        current=sha,
        switched=True,
        restart=True,
        next="按手册连接 Host，配置独立密钥后只读核对工具。",
    )


def diagnose(project, opt, status):
    checks = dict(
        source="未验证",
        dependencies="未验证",
        protocol="未验证",
        credentials="未验证",
        proxy=proxy_mode(),
        workspaces="未验证",
    )
    status.update(checks=checks, stage="诊断安装", restart=None)
    require(project.is_dir(), "PROJECT_NOT_FOUND")
    checks["source"] = "异常"
    origin(project)
    head = git(project, "rev-parse", "HEAD")
    version = project_version(project, head)
    expected = KNOWN.get(version) or git(ROOT, "rev-parse", f"refs/tags/v{version}^{{commit}}")
    require(head == expected, "安装版本与发布目标不一致")
    changes(project)
    status.update(current=head, version=version)
    checks["source"] = "通过"
    dirs = [directory(w) for w in opt["workspaces"]]
    states = [directory(s) / ".replicator" for s in opt["states"]]
    if dirs or states:
        checks["workspaces"] = "通过" if all(p.is_dir() for p in dirs + states) else "异常"
    checks["configuration"] = (
        "安装根 .env，缺失字段按进程及用户环境读取"
        if (project / ".env").is_file()
        else "进程及用户环境"
    )
    os.environ["UV_OFFLINE"] = "1"
    verify_environment(project, head, version, checks)
    python = project / ".venv/Scripts/python.exe"
    try:
        invoke(
            python,
            "-I",
            "-B",
            "-c",
            "from pathlib import Path; import sys; "
            "from image_replicator.config import read_keys; read_keys(Path(sys.argv[1]))",
            project,
            cwd=ROOT,
        )
        checks["credentials"] = "已配置，未验证远端认证"
    except Stop:
        checks["credentials"] = "未配置或无效"
    require(checks["workspaces"] != "异常", "状态目录缺失")
    finish(status, "diagnose", next="按检查结果核对本机配置，未请求供应商。")


def environment_files(env: Path) -> tuple[list[Path], list[Path]]:
    """List uv bootstrap and installed files. Stop before removal on unknown content."""
    site = env / "Lib/site-packages"
    owned = {env / name for name in ("pyvenv.cfg", ".gitignore", "CACHEDIR.TAG", ".lock")}
    owned.update(site / name for name in ("_virtualenv.py", "_virtualenv.pth"))
    owned.update(
        env / "Scripts" / name
        for name in (
            "activate",
            "activate_this.py",
            "activate.bat",
            "activate.csh",
            "activate.fish",
            "activate.nu",
            "activate.ps1",
            "activate.xsh",
            "deactivate.bat",
            "pydoc.bat",
            "python.exe",
            "pythonw.exe",
        )
    )
    for record in site.glob("*.dist-info/RECORD"):
        with record.open(encoding="utf8", newline="") as stream:
            owned.update(Path(os.path.abspath(site / row[0])) for row in csv.reader(stream) if row)
    files, directories = [], []
    for root, _, names in env.walk(top_down=False, on_error=raise_io):
        directories.append(root)
        for name in names:
            path = root / name
            source = path
            if path.suffix == ".pyc" and path.parent.name == "__pycache__":
                try:
                    source = Path(importlib.util.source_from_cache(str(path)))
                except ValueError:
                    pass  # Only explicitly listed files are accepted below.
            require(path in owned or source in owned, "环境归属不明，请先迁出自建文件")
            files.append(path)
    return files, directories


def uninstall(project, opt, status):
    status.update(stage="核对卸载归属", removed=0)
    idle(project)
    sha = git(project, "rev-parse", "HEAD")
    version = project_version(project, sha)
    expected = KNOWN.get(version) or git(ROOT, "rev-parse", f"refs/tags/v{version}^{{commit}}")
    require(sha == expected, "安装来源不符")
    changes(project)
    files = [
        safe(project / name) for name in paths(project, "ls-tree", "-r", "--name-only", "-z", sha)
    ]
    env = safe(project / ".venv")
    roots = [directory(p) for p in opt["workspaces"] + opt["states"]]
    roots.extend(p for name in (".env", ".replicator") if (p := safe(project / name)).exists())
    for p in files:
        require(
            p.is_file()
            and not private(p.relative_to(project).as_posix(), b"")
            and all(separate(p, r) for r in roots),
            "卸载路径冲突",
        )
    if env.exists():
        owned = {
            "Lib",
            "Scripts",
            "pyvenv.cfg",
            ".gitignore",
            "CACHEDIR.TAG",
            ".lock",
            "Include",
            "share",
        }
        require(all(p.name in owned for p in env.iterdir()), "环境归属不明")
        require(
            all(separate(env, r) for r in roots) and (env / "pyvenv.cfg").is_file(), "环境归属不明"
        )
        invoke(
            env / "Scripts/python.exe",
            "-I",
            "-B",
            ROOT / "scripts/verify_upgrade.py",
            project,
            sha,
            project_version(project, sha),
        )
    before = snapshot(roots)
    idle(project)
    directories = []
    if env.exists():
        dependencies, directories = environment_files(env)
        files.extend(dependencies)
    check_access(files, deleting=True)
    status.update(stage="卸载")
    for p in files:
        p.unlink()
        status["removed"] += 1
    for folder in directories:
        folder.rmdir()
    idle(project)
    require(
        not env.exists() and not any(p.exists() for p in files) and snapshot(roots) == before,
        "卸载复核失败",
    )
    status["processes"] = "无关联运行进程"
    try:
        startup = invoke(
            "pwsh",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            r"""
$ErrorActionPreference='Stop'
$count=0
foreach ($folder in 'Startup','CommonStartup') {
    $path=[Environment]::GetFolderPath($folder)
    if ($path -and (Test-Path -LiteralPath $path)) {
        foreach ($file in Get-ChildItem -LiteralPath $path -File -Filter '*.lnk') {
            $shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut($file.FullName)
            $cmd=$shortcut.TargetPath+' '+$shortcut.Arguments
            if ($cmd -match [regex]::Escape($env:REPLICATOR_CHECK_ROOT)) { $count++ }
        }
    }
}
$count
""",
            timeout=15,
        )
        status["startup"] = "启动文件夹中引用该安装的快捷方式数 " + str(int(startup))
    except (Stop, ValueError, OSError, subprocess.TimeoutExpired):
        status["startup"] = "未验证启动文件夹，请手动核对"
    finish(
        status,
        "uninstall",
        restart=False,
        next="保留配置、数据、Git 历史和恢复资料。请另行核对 Host 注册及自启动项。",
    )


def record_info(project, record):
    try:
        require(record.is_absolute(), "RECORD_INVALID")
        data = json.loads(safe(record).read_text("utf8"))
        require(
            isinstance(data, dict)
            and record.name == "record.json"
            and re.fullmatch("replicator-[a-f0-9]{32}", record.parent.name)
            and data["project"] == str(project)
            and data["backup"] == str(record.parent)
            and data["backup_id"] == record.parent.name
            and data["source"] in KNOWN.values(),
            "RECORD_INVALID",
        )
        require(data["format"] != 2, "OLD_RECORD")
        require(
            data["format"] == 3
            and data["tool"] == git(ROOT, "rev-parse", "HEAD")
            and data["data_format"] == "unchanged"
            and re.fullmatch("[0-9a-f]{40}", data["target"])
            and re.fullmatch("[a-z_]+", data["stage"])
            and isinstance(data["workspaces"], list)
            and isinstance(data["states"], list)
            and data["saved_env"] == str(project / ".git" / record.parent.name / "environment"),
            "RECORD_INVALID",
        )
        return data
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise Stop("RECORD_INVALID") from exc


def load_record(project: Path, record: Path, head: str | None):
    data = record_info(project, record)
    require(
        data.get("verified")
        and data["stage"] in {"switching", "installing", "validating", "complete"}
        and (
            head is None
            or head == data["target"]
            or (head == data["source"] and data["stage"] == "switching")
        ),
        "RECORD_INVALID",
    )
    validate_backup(record.parent, data["files"])
    read_copy(record.parent, data["source_copy"])
    return data


def check_lock(project, sha):
    lock = tomllib.loads(git(project, "show", sha + ":uv.lock"))
    require(lock.get("version") == 1 and isinstance(lock.get("revision", 0), int), "UV_INVALID")


def describe_record(project, record, status):
    data = record_info(project, record)
    status.update(
        source=data["source"],
        last_stage=data["stage"],
        last_completed=data.get("last_completed"),
        backup_id=data["backup_id"],
        backup_verified=data.get("verified", False),
        failure_stage=data.get("failure_stage"),
    )
    return data


def pending_info(project: Path, record: Path) -> dict:
    """Report the previous operation without treating it as this invocation's record."""
    result = dict(backup_id="未知", last_completed="未知", failure_stage="未知", current="未知")
    if (project / ".git").is_dir():
        try:
            head = git(project, "rev-parse", "HEAD")
            if re.fullmatch("[0-9a-f]{40}", head):
                result["current"] = head
        except (Stop, OSError, subprocess.TimeoutExpired):
            pass  # A broken checkout does not invalidate an external record.
    try:
        data = record_info(project, record)
    except (Stop, OSError, subprocess.TimeoutExpired):
        return result
    result["backup_id"] = data["backup_id"]
    step = data.get("last_completed")
    if type(step) is int and 0 <= step <= 8:
        result["last_completed"] = step
    stage = data.get("failure_stage")
    if isinstance(stage, str) and re.fullmatch(r"[一-鿿 MCP]{1,32}", stage):
        result["failure_stage"] = stage
    return result


def new_folder(parent):
    parent.mkdir(parents=True, exist_ok=True)
    folder = parent / ("replicator-" + uuid.uuid4().hex)
    folder.mkdir()
    protect(folder)
    return folder


def sync_env(project, python, *, env=None):
    invoke(
        "uv", "sync", "--locked", "--no-dev", "--python", python, cwd=project, timeout=1200, env=env
    )


def refresh_editable(project: Path, python: Path, *, env=None) -> None:
    """Build only the editable project, using the same flags for trial and rollback."""
    invoke(
        "uv",
        "pip",
        "install",
        "--no-deps",
        "--python",
        python,
        "--editable",
        ".",
        cwd=project,
        env=env,
    )


def trial_recovery(folder: Path, data: dict, *, prepare: bool = False, reuse: bool = False) -> None:
    """Try the original lock outside the installation, using only this backup offline."""
    with tempfile.TemporaryDirectory(prefix="eir-") as tmp:
        trial = Path(tmp) / "source"
        git(ROOT, "clone", "--no-checkout", folder / data["bundle"], trial)
        git(trial, "switch", "--detach", data["source"])
        require(
            hashlib.sha256(git(trial, "show", "HEAD:uv.lock").encode()).hexdigest()
            == data["lock_sha256"],
            "RECOVERY_MISSING",
        )
        env = dict(os.environ, UV_CACHE_DIR=str(folder / data["cache"]))
        if prepare:
            env["UV_PROJECT_ENVIRONMENT"] = str(Path(tmp) / "prepare")
            sync_env(trial, data["python"], env=env)
        offline = Path(tmp) / "offline"
        env.update(UV_PROJECT_ENVIRONMENT=str(offline), UV_OFFLINE="1")
        if reuse:
            # Even a retained venv needs the editable build backend after checkout.
            invoke("uv", "venv", "--python", data["python"], offline, cwd=trial, env=env)
            refresh_editable(trial, offline / "Scripts/python.exe", env=env)
            return
        sync_env(trial, data["python"], env=env)
        invoke("uv", "pip", "check", "--python", offline / "Scripts/python.exe", env=env)


def prepare_upgrade(project, opt, status):
    status.update(stage="确认对象", last_completed=0)
    source = git(project, "rev-parse", "HEAD")
    version = project_version(project, source)
    require_source(version, source)
    require(opt["tag"] != "v" + version, "请核对目标版本")
    backup = safe(Path(opt["backup"]))
    require(separate(backup, project) and separate(backup, ROOT), "备份位置不安全")
    for value in opt["workspaces"] + opt["states"]:
        require(separate(backup, directory(value)), "数据与备份重叠")
    status.update(source=source, current=source, stage="准备材料", last_completed=1)
    target_release(opt["tag"], opt["commit"])
    check_lock(ROOT, opt["commit"])
    check_lock(project, source)
    tag = "v" + version
    verify_tag(project, tag, source, True)
    verify_tag(project, opt["tag"], opt["commit"])
    runtime = safe(project / ".venv/Scripts/python.exe")
    require(runtime.is_file(), "原虚拟环境不完整")
    py = safe(
        Path(invoke(runtime, "-I", "-B", "-c", "import sys; print(sys._base_executable)")).resolve(
            strict=True
        )
    )
    require(separate(py, project) and py.is_file(), "RECOVERY_MISSING")
    folder = new_folder(backup)
    record = folder / "record.json"
    status.update(record=str(record), backup_id=folder.name)
    opt["folder"] = folder
    data = dict(
        format=3,
        tool=git(ROOT, "rev-parse", "HEAD"),
        backup_id=folder.name,
        source=source,
        target=opt["commit"],
        backup=str(folder),
        project=str(project),
        saved_env=str(project / ".git" / folder.name / "environment"),
        workspaces=opt["workspaces"],
        states=opt["states"],
        data_format="unchanged",
        last_completed=1,
        verified=False,
        stage="preparing",
        python=str(py),
        python_version=invoke(py, "--version"),
        uv=opt["uv"],
        uv_version=status.get("uv_version"),
        bundle="original.bundle",
        cache="dependencies",
    )
    atomic(record, data)
    size = sum(p.stat().st_size for p in runtime.parents[1].rglob("*") if p.is_file())
    require(
        min(shutil.disk_usage(project).free, shutil.disk_usage(folder).free) > size * 2,
        "备份空间不足",
    )
    bundle = folder / data["bundle"]
    git(ROOT, "bundle", "create", bundle, "refs/tags/" + tag)
    git(ROOT, "bundle", "verify", bundle)
    data["bundle_sha256"] = digest(bundle)
    data["lock_sha256"] = hashlib.sha256(
        git(ROOT, "show", source + ":uv.lock").encode()
    ).hexdigest()
    trial_recovery(folder, data, prepare=True)
    invoke("uv", "sync", "--locked", "--no-dev", "--dry-run", "--python", sys.executable, cwd=ROOT)
    data.update(stage="materials_ready", last_completed=2)
    atomic(record, data)
    status.update(last_completed=2)
    opt["materials"] = data


def recover_root(project, record, status):
    status.update(stage="核对原升级记录")
    missing = not project.exists() or not any(project.iterdir())
    data = load_record(project, record, None if missing else git(project, "rev-parse", "HEAD"))
    require(
        data["bundle"] == "original.bundle" and data["cache"] == "dependencies", "RECORD_INVALID"
    )
    folder = record.parent
    bundle = safe(folder / data["bundle"])
    cache = safe(folder / data["cache"])
    python = safe(Path(data["python"]))
    require(
        bundle.is_file()
        and digest(bundle) == data["bundle_sha256"]
        and cache.is_dir()
        and python.is_file()
        and invoke(python, "--version") == data["python_version"],
        "RECOVERY_MISSING",
    )
    for raw, entries in data["files"].items():
        root = safe(Path(raw))
        require(root.exists() and all((root / rel).exists() for rel in entries), "DATA_MISSING")
    reuse = not missing and safe(Path(data["saved_env"]) / "Scripts/python.exe").is_file()
    status.update(stage="离线预检原环境")
    try:
        trial_recovery(folder, data, reuse=reuse)
    except (Stop, OSError, subprocess.TimeoutExpired) as exc:
        raise Stop("RECOVERY_MISSING") from exc
    os.environ.update(UV_OFFLINE="1", UV_CACHE_DIR=str(cache))
    if missing:
        idle(project)
        git(ROOT, "clone", "--no-checkout", bundle, project)
        git(project, "remote", "set-url", "origin", "https://github.com/" + REPO)
        git(project, "switch", "--detach", data["source"])
        exact(project, data["source"])
        status["rebuilt"] = True
    require(
        hashlib.sha256(git(project, "show", data["source"] + ":uv.lock").encode()).hexdigest()
        == data["lock_sha256"],
        "RECOVERY_MISSING",
    )


def execute(options: dict, progress: dict):
    require(
        os.name == "nt" and sys.version_info[:3] == (3, 12, 14), "需要 Windows 和 Python 3.12.14"
    )
    mode = options.get("proxy_mode", "environment")
    require(mode in {"environment", "direct"}, "PROXY_INVALID")
    os.environ.update(REPLICATOR_PROBE_MODE=mode, GIT_OPTIONAL_LOCKS="0")
    action = options["action"]
    project = safe(Path(options["project"]))
    require(separate(ROOT, project), "请从独立工具副本运行")
    record = Path(options["record"]) if options.get("record") else None
    if os.environ.get("REPLICATOR_BUNDLE"):
        os.environ["REPLICATOR_UV"] = str(ROOT / "private/uv/uv.exe")
        return packaged(project, options, progress, record)
    if record:
        describe_record(project, record, progress)
    if action not in {"install", "diagnose"} and not project.is_dir() and not record:
        raise Stop("PROJECT_NOT_FOUND")
    progress.update(python=sys.version.split()[0])
    if action == "install":
        progress["project"] = str(project)
    check_uv(options, progress)
    project_version(ROOT, git(ROOT, "rev-parse", "HEAD"))
    if action == "diagnose":
        return diagnose(project, options, progress)
    if action == "install":
        return install(project, options, progress)
    if project.exists() and any(project.iterdir()):
        origin(project)
        safe(project / ".git")
    if action == "uninstall":
        with exclusive(project, status=progress):
            return uninstall(project, options, progress)
    require(action in {"upgrade", "rollback"}, "入口无效")
    with exclusive(project, record, status=progress) as point:
        if action == "upgrade":
            prepare_upgrade(project, options, progress)
        options["point"] = point
        if action == "rollback":
            recover_root(project, record, progress)
        maintain(project, options, progress)


def maintain(project: Path, opt: dict, status: dict) -> None:
    """Back up on either path. A rollback never copies an old workspace over current data."""
    rollback = opt["action"] == "rollback"
    status["stage"] = "检查服务和文件占用"
    idle(project)
    status["stage"] = "核对安装和发布目标"
    head = git(project, "rev-parse", "HEAD")
    status.update(source=head, current=head)
    tool = git(ROOT, "rev-parse", "HEAD")
    version = project_version(project, head)
    local_changes = changes(project, not rollback and opt.get("overwrite", False))
    require(not rollback or not local_changes, "回滚前请先保存本地改动")
    original = {}
    work = list(opt["workspaces"])
    states = list(opt["states"])
    env = safe(project / ".venv")
    if rollback:
        status["stage"] = "核对原升级记录"
        record = safe(Path(opt["record"]))
        data = load_record(project, record, None if status.get("rebuilt") else head)
        original = read_copy(record.parent, data["source_copy"])
        backup = record.parent.parent
        work = list(dict.fromkeys(data["workspaces"] + work))
        states = list(dict.fromkeys(data["states"] + states))
        sha = data["source"]
        tag = "v" + project_version(project, sha)
        saved = Path(data["saved_env"])
    else:
        sha, tag = opt["commit"], opt["tag"]
        require_source(version, head)
        require(tag != "v" + version, "请核对源版本及目标 SHA")
        require(head == status.get("source") and head == opt["materials"]["source"], "现场已变化")
        require((env / "Scripts/python.exe").is_file(), "原虚拟环境不完整")
        backup = safe(Path(opt["backup"]))
    verify_tag(project, tag, sha)
    require(separate(backup, project) and separate(backup, ROOT), "备份位置不安全")
    status.update(stage="确认数据", last_completed=3)
    roots = sources(project, backup, work, states, not work if rollback else opt["empty"])
    check_switch(
        project,
        sha,
        tree_repo=project if rollback else ROOT,
        restore=set(local_changes) | set(original),
    )
    status["stage"] = "核对备份和安装空间"
    size = sum(p.stat().st_size for p in env.rglob("*") if p.is_file())
    require(shutil.disk_usage(project).free > size, "请为新环境预留空间")
    status["stage"] = "复制并核对备份"
    status.update(last_completed=4)
    folder, manifest = backup_data(backup, roots, opt.get("folder"))
    status.update(backup_verified=False, backup=str(folder))
    if not rollback:
        record = folder / "record.json"
        saved = project / ".git" / folder.name / "environment"
        data = dict(
            format=3,
            tool=tool,
            backup_id=folder.name,
            branch=git(project, "rev-parse", "--abbrev-ref", "HEAD"),
            source_copy=source_copy(folder, local_changes),
            recovery=["rollback.ps1", "-ProjectDir", str(project), "-Record", str(record)],
            project=str(project),
            source=head,
            target=sha,
            saved_env=str(saved),
            backup=str(folder),
            workspaces=work,
            states=states,
            files=manifest,
        )
        data.update(opt["materials"], verified=True, last_completed=5)
    else:
        data["rollback_backup"] = str(folder)
        data["rollback_files"] = manifest

    def save(stage: str) -> None:
        if stage == "installing":
            data["last_completed"] = 6
        if stage == "validating":
            data.update(last_completed=7, migration="同版数据格式，无需迁移")
        if stage in {"rolled_back", "complete"}:
            data.update(last_completed=8, failure_stage=None)
        data["stage"] = stage
        atomic(record, data)

    status["stage"] = "核对目标标签"
    verify_tag(project, tag, sha, True)
    idle(project)
    require(snapshot(roots) == manifest, "备份后数据变化")
    require(
        git(project, "rev-parse", "HEAD") == head and changes(project, True) == local_changes,
        "现场已变化",
    )
    check_switch(project, sha, restore=set(original) | set(local_changes))
    status["stage"] = "保留当前环境"
    destination = project / ".git" / folder.name
    destination.mkdir()
    retained = destination / "environment"
    if not rollback:
        save("prepared")
    previous_stage = data["stage"]
    status["record"] = str(record)
    if not rollback:
        require(
            json.loads(record.read_text("utf8")) == data
            and data["recovery"]
            == ["rollback.ps1", "-ProjectDir", str(project), "-Record", str(record)],
            "记录未成功保存",
        )
        require(read_copy(folder, data["source_copy"]) == local_changes, "源码备份不完整")
    status.update(backup_verified=True, backup_id=data["backup_id"], last_completed=5)
    opt["point"](record)
    try:
        save("rolling_back" if rollback else "switching")
        status["switched"] = "unknown"
        if env.exists():
            env.rename(retained)
        if local_changes:
            status["stage"] = "还原核准路径"
            git(
                project,
                "--literal-pathspecs",
                "restore",
                "--source=HEAD",
                "--staged",
                "--worktree",
                "--",
                *local_changes,
            )
            exact(project, head)
        status["stage"] = "切换程序"
        git(project, "switch", "--detach", "--no-overwrite-ignore", sha)
        exact(project, sha)
    except Exception:
        status["current"] = git(project, "rev-parse", "HEAD")
        if status["current"] == head:
            current = changes(project, True)
            if current == local_changes:
                if retained.exists() and not env.exists():
                    retained.rename(env)
                if env.exists():
                    status["switched"] = False
                    save(previous_stage if rollback else "stopped")
                    opt["point"](None)
            elif not current and retained.exists():
                status["switched"] = "partial"
        raise
    status.update(switched=True, current=sha)
    if rollback:
        status["stage"] = "恢复原环境"
        if safe(saved / "Scripts/python.exe").is_file():
            saved.rename(env)
        else:
            sync_env(project, data["python"])
        restore_copy(project, original)
        # A checkout changes the editable project's build timestamps. Refresh only
        # this distribution, then verify the restored dependencies against the lock.
        status["stage"] = "刷新原项目安装"
        refresh_editable(project, env / "Scripts/python.exe")
    else:
        status["stage"] = "按锁安装依赖"
        save("installing")
        invoke(
            "uv", "sync", "--locked", "--no-dev", "--python", "3.12.14", cwd=project, timeout=1200
        )
        save("validating")
    status.update(stage="核对目标版本、依赖和 MCP", last_completed=7)
    verify_environment(project, sha, tag[1:])
    status["stage"] = "确认业务数据保留"
    require(snapshot(roots) == manifest, "数据或权限发生变化，请保留备份并核查")
    require(
        git(project, "rev-parse", "HEAD") == sha and changes(project, True) == original,
        "最终源码不符",
    )
    save("rolled_back" if rollback else "complete")
    opt["point"](None)
    print(
        json.dumps(
            dict(
                status="passed",
                rebuilt=status.get("rebuilt", False),
                source=head,
                source_version=version,
                target=sha,
                version=tag[1:],
                backup_id=data["backup_id"],
                current_data_backup=folder.name,
                stage="8 完成",
                last_completed=8,
                restart=True,
                uv_version=status.get("uv_version"),
                migration="同版数据格式，无需迁移",
                record_location="BackupRoot/" + folder.name + "/record.json"
                if not rollback
                else "原升级记录",
                switched=True,
                marker=(
                    f"ROLLBACK_OK {sha} {data['backup_id']}"
                    if rollback
                    else f"UPGRADE_OK {tag} {sha} {folder.name}"
                ),
                checks="backup, lock, dependencies, version, stdio, retention",
                next="重启 Host 后只读查询原任务",
            ),
            ensure_ascii=False,
        )
    )


INSTANCE = ".eir-install.json"


def instance(pins):
    names = pins["managed"]
    wheel = PACKAGE.replace("-", "_") + "-" + pins["tag"][1:] + "-py3-none-any.whl"
    require(
        set(names) == {"pyproject.toml", "uv.lock", "runtime.txt", wheel}
        and pins["repository"] == REPO
        and pins["platform"] == "windows-x86_64"
        and pins["published"]
        and RELEASE["windows_required"](pins["tag"])
        and RELEASE["evidence_format"](pins["tag"], pins["target"]) == 3,
        "RECORD_INVALID",
    )
    return dict(
        source="windows",
        version=pins["tag"][1:],
        commit=pins["target"],
        manifest=RELEASE["digest"](RELEASE["canonical"](names)),
        entry=".venv/Scripts/python.exe",
    )


def package_files(project, pins):
    expected = instance(pins)
    record = safe(project / INSTANCE)
    require(
        not (project / ".git").exists()
        and record.is_file()
        and json.loads(record.read_bytes()) == expected,
        "RECORD_INVALID",
    )
    for name, value in pins["managed"].items():
        require(digest(safe(project / name)) == value, "RECORD_INVALID")
    return set(pins["managed"]) | {INSTANCE}


def install_wheel(project, pins, python):
    venv = project / ".venv"
    invoke("uv", "venv", "--python", python, venv, cwd=project)
    runtime = venv / "Scripts/python.exe"
    invoke(
        "uv",
        "sync",
        "--locked",
        "--no-dev",
        "--no-install-project",
        "--python",
        python,
        cwd=project,
        timeout=1200,
    )
    (wheel,) = [project / n for n in pins["managed"] if n.endswith(".whl")]
    invoke("uv", "pip", "install", "--no-deps", "--python", runtime, wheel, cwd=project)
    verify_environment(project, "wheel", pins["tag"][1:])


def deploy(project, pins):
    project.mkdir(exist_ok=True, parents=True)
    for name, value in pins["managed"].items():
        require(
            digest(ROOT / name) == value and not safe(project / name).exists(), "RECORD_INVALID"
        )
        shutil.copyfile(ROOT / name, project / name)
    atomic(project / INSTANCE, instance(pins))
    install_wheel(project, pins, sys.executable)
    package_files(project, pins)


def original_pins(pins):
    previous = os.getenv("REPLICATOR_PREVIOUS")
    if not previous:
        return pins
    path = safe(Path(previous))
    require(path.parent != Path(os.environ["REPLICATOR_RELEASE_FILES"]), "RECORD_INVALID")
    result = json.loads(path.read_bytes())
    instance(result)
    require(
        tuple(map(int, result["tag"][1:].split(".")))
        <= tuple(map(int, pins["tag"][1:].split("."))),
        "RECORD_INVALID",
    )
    return result


def move_program(src, dest, names):
    for name in sorted(names):
        source = safe(src / name)
        target = safe(dest / name)
        require(
            source.is_relative_to(src) and target.is_relative_to(dest) and not target.exists(),
            "切换会覆盖未受管文件",
        )
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.move(source, target)


def check_program(project, names):
    files = [safe(project / name) for name in names if name != ".git"]
    if (project / ".venv").exists():
        files += environment_files(project / ".venv")[0]
    check_access(files, deleting=True)


def stopped_data(roots):
    # Existing workers own execution.lock. A pending receipt alone is not a running job.
    for root in roots:
        if not root.is_dir():
            continue
        state = root if root.name == ".replicator" else root / ".replicator"
        lock = safe(state / "execution.lock")
        if lock.is_file():
            check_access([lock])
        if state.is_dir():
            check_access(list(state.glob("*.sqlite")))


def package_upgrade(project, opt, status, pins, point):
    folder = safe(Path(opt["backup"]))
    require(separate(folder, ROOT) and separate(folder, project), "备份位置不安全")
    roots = sources(project, folder, opt["workspaces"], opt["states"], opt["empty"])
    stopped_data(roots)
    status.update(stage="确认对象", last_completed=0)
    old = None
    if (project / ".git").exists():
        origin(project)
        source = git(project, "rev-parse", "HEAD")
        version = project_version(project, source)
        require_source(version, source)
        verify_tag(project, "v" + version, source, True)
        check_lock(project, source)
        edits = changes(project, opt.get("overwrite", False))
        names = {n for n in paths(project, "ls-files", "-z") if safe(project / n).is_file()} | {
            ".git"
        }
        require(not any(private(n, b"") for n in names - {".git"}), "含私有内容")
        require((project / ".venv/Scripts/python.exe").is_file(), "OLD_ENV_MISSING")
    else:
        old = original_pins(pins)
        names = package_files(project, old)
        source, version = old["target"], old["tag"][1:]
    for name in (set(pins["managed"]) | {INSTANCE}) - names:
        require(not safe(project / name).exists(), "切换会覆盖未受管文件")
    status.update(stage="准备材料", source=source, last_completed=1)
    idle(project)
    check_program(project, names)
    folder = new_folder(folder)
    record = folder / "record.json"
    status.update(backup_id=folder.name, record=str(record))
    data = dict(
        format=4,
        source=source,
        version=version,
        backup_id=folder.name,
        backup=str(folder),
        target=pins["target"],
        tool=str(ROOT),
        project=str(project),
        names=sorted(names),
        workspaces=opt["workspaces"],
        states=opt["states"],
        empty=opt["empty"],
        old=old,
        python=sys.executable,
        stage="preparing",
        cache="dependencies",
        bundle="original.bundle",
        data_format="unchanged",
    )
    atomic(record, data)
    cache = folder / "dependencies"
    seed = os.getenv("REPLICATOR_OFFLINE_CACHE")
    if seed and os.getenv("UV_OFFLINE") == "1":
        require(separate(directory(seed), folder), "备份位置不安全")
        shutil.copytree(directory(seed), cache)
    os.environ["UV_CACHE_DIR"] = str(cache)
    with installation_trial(status) as temp:
        deploy(Path(temp), pins)
        if old:
            trial = Path(temp) / "previous"
            trial.mkdir()
            for name in names:
                shutil.copyfile(project / name, trial / name)
            install_wheel(trial, old, sys.executable)
    if not old:
        bundle = folder / data["bundle"]
        git(project, "bundle", "create", bundle, "refs/tags/v" + version)
        data.update(
            lock_sha256=hashlib.sha256(
                git(project, "show", source + ":uv.lock").encode()
            ).hexdigest(),
            bundle_sha256=digest(bundle),
            source_copy=source_copy(folder, edits),
        )
        trial_recovery(folder, data, prepare=True)
    status.update(stage="停写与备份", last_completed=2)
    idle(project)
    stopped_data(roots)
    _, data["files"] = backup_data(folder.parent, roots, folder)
    data["hashes"] = {n: digest(project / n) for n in names - {".git"}}
    if not old:
        require(
            changes(project, True) == edits and git(project, "rev-parse", "HEAD") == source,
            "原程序已变化",
        )
    else:
        package_files(project, old)
    require(snapshot(roots) == data["files"], "备份后数据变化")
    check_program(project, names)
    status.update(stage="切换程序", backup_verified=True, last_completed=5)
    data.update(stage="switching", verified=True, last_completed=5)
    data["migration"] = "无需迁移"
    atomic(record, data)
    point(record)
    status["switched"] = True
    original = folder / "original"
    move_program(project, original, names | {".venv"})
    require(all(digest(original / n) == h for n, h in data["hashes"].items()), "RECOVERY_MISSING")
    data.update(stage="installing", last_completed=6)
    status.update(stage="安装与验收", last_completed=6)
    atomic(record, data)
    os.environ["UV_OFFLINE"] = "1"
    deploy(project, pins)
    require(snapshot(roots) == data["files"], "数据发生变化")
    data.update(stage="complete", last_completed=8)
    atomic(record, data)
    point(None)
    finish(
        status,
        "upgrade",
        last_completed=8,
        restart=True,
        target=pins["target"],
        migration="无需迁移",
        marker=f"UPGRADE_OK {pins['tag']} {pins['target']} {folder.name}",
    )


def package_rollback(project, opt, status, pins, record, point):
    os.environ["UV_OFFLINE"] = "1"
    data = json.loads(safe(record).read_bytes())
    folder = record.parent
    require(data.get("format") == 4, "OLD_RECORD")
    require(
        record.name == "record.json"
        and data["verified"]
        and data["stage"] in {"complete", "installing", "switching"}
        and data["project"] == str(project)
        and data["backup"] == str(folder)
        and data["tool"] == str(ROOT)
        and data["target"] == pins["target"]
        and data["backup_id"] == folder.name
        and re.fullmatch("replicator-[a-f0-9]{32}", folder.name)
        and data["python"] == sys.executable
        and data["cache"] == "dependencies"
        and data["bundle"] == "original.bundle"
        and data["data_format"] == "unchanged",
        "RECORD_INVALID",
    )
    validate_backup(folder, data["files"])
    original = folder / "original"
    names = set(data["names"])
    require(
        all(not Path(n).is_absolute() and ".." not in Path(n).parts for n in names),
        "RECORD_INVALID",
    )
    old = data["old"]
    require(names == set(data["hashes"]) | (set() if old else {".git"}), "RECORD_INVALID")
    idle(project)
    targets = package_files(project, pins) if (project / INSTANCE).exists() else set()
    if data["stage"] == "installing" and not targets:
        # A copy can fail before the instance marker is written.
        for name, value in pins["managed"].items():
            if safe(project / name).exists():
                require(digest(project / name) == value, "RECORD_INVALID")
                targets.add(name)
    require(targets or not project.exists() or data["stage"] != "complete", "RECORD_INVALID")
    check_program(project, targets)
    require(not any((project / n).exists() for n in names - targets), "切换会覆盖未受管文件")
    roots = sources(project, folder, data["workspaces"], data["states"], data["empty"])
    require(all(Path(p).exists() for p in data["files"]), "DATA_MISSING")
    cache = safe(folder / "dependencies")
    require(cache.is_dir(), "RECOVERY_MISSING")
    os.environ["UV_CACHE_DIR"] = str(cache)
    require(
        all(digest(safe(original / n)) == h for n, h in data["hashes"].items()), "RECOVERY_MISSING"
    )
    reuse = (original / ".venv/Scripts/python.exe").is_file()
    if reuse:
        try:
            invoke(
                original / ".venv/Scripts/python.exe",
                "-I",
                "-B",
                "-c",
                "import sys; assert sys.version_info[:3]==(3,12,14)",
            )
            invoke("uv", "pip", "check", "--python", original / ".venv/Scripts/python.exe")
        except (Stop, OSError):
            reuse = False
    try:
        if old:
            require(
                old == original_pins(pins)
                and names == package_files(original, old)
                and data["source"] == old["target"]
                and data["version"] == old["tag"][1:],
                "RECORD_INVALID",
            )
            with installation_trial(status) as temp:
                for n in names:
                    shutil.copyfile(original / n, Path(temp) / n)
                install_wheel(Path(temp), old, sys.executable)
        else:
            require_source(data["version"], data["source"])
            origin(original)
            require(
                git(original, "rev-parse", "HEAD") == data["source"]
                and digest(folder / data["bundle"]) == data["bundle_sha256"]
                and changes(original, True) == read_copy(folder, data["source_copy"]),
                "RECOVERY_MISSING",
            )
            trial_recovery(folder, data, reuse=reuse)
    except (Stop, OSError, subprocess.SubprocessError) as exc:
        raise Stop("RECOVERY_MISSING") from exc
    idle(project)
    stopped_data(roots)
    current, manifest = backup_data(folder.parent, roots)
    data.update(rollback_files=manifest, rollback_backup=str(current), stage="rolling_back")
    status.update(backup_id=folder.name, backup_verified=True, stage="恢复原程序")
    point(record)
    atomic(record, data)
    status["switched"] = True
    move_program(
        project,
        current / "replaced",
        targets | ({".venv"} if (project / ".venv").exists() else set()),
    )
    project.mkdir(exist_ok=True)
    move_program(original, project, names | ({".venv"} if reuse else set()))
    if old:
        if not reuse:
            install_wheel(project, old, sys.executable)
        package_files(project, old)
        verify_environment(project, "wheel", data["version"])
    else:
        if reuse:
            refresh_editable(project, project / ".venv/Scripts/python.exe")
        else:
            sync_env(project, sys.executable)
        verify_environment(project, data["source"], data["version"])
        require(changes(project, True) == read_copy(folder, data["source_copy"]), "恢复差异")
    require(snapshot(roots) == manifest, "DATA_MISSING")
    data.update(stage="rolled_back", last_completed=8)
    atomic(record, data)
    point(None)
    finish(
        status,
        "rollback",
        marker=f"ROLLBACK_OK {data['source']} {folder.name}",
        last_completed=8,
        restart=True,
        rebuilt=not reuse,
        version=data["version"],
    )


def packaged(project, opt, status, record):
    action = opt["action"]
    pins = json.loads(Path(os.environ["REPLICATOR_RELEASE_RECORD"]).read_bytes())
    qualify(opt.get("tag", pins["tag"]), opt.get("commit", pins["target"]))
    status.update(
        project=str(project),
        tool_version=pins["tag"],
        python=sys.version.split()[0],
        uv_version=invoke("uv", "--version").split()[1],
    )
    instance(pins)
    if action == "diagnose":
        if record:
            saved = json.loads(safe(record).read_bytes())
            require(saved.get("format") == 4, "OLD_RECORD")
            require(
                saved["project"] == str(project)
                and saved["tool"] == str(ROOT)
                and saved["backup"] == str(record.parent)
                and saved["backup_id"] == record.parent.name,
                "RECORD_INVALID",
            )
            status.update(last_stage=saved["stage"], backup_id=saved["backup_id"])
        if not (project / INSTANCE).exists():
            return diagnose(project, opt, status)
        os.environ["UV_OFFLINE"] = "1"
        prior = original_pins(pins)
        package_files(project, prior)
        checks = {"source": "通过"}
        status.update(checks=checks, stage="诊断安装")
        verify_environment(project, "wheel", prior["tag"][1:], checks)
        return finish(status, action, current=prior["target"], version=prior["tag"][1:])
    with exclusive(project, record, status=status) as point:
        if action == "install":
            require(not project.exists() or not any(project.iterdir()), "NOT_EMPTY")
            status["stage"] = "准备首装依赖"
            with installation_trial(status) as temp:
                deploy(Path(temp), pins)
            require(not project.exists() or not any(project.iterdir()), "NOT_EMPTY")
            status.update(stage="锁定安装", switched=True)
            os.environ["UV_OFFLINE"] = "1"
            deploy(project, pins)
            return finish(
                status,
                action,
                version=pins["tag"][1:],
                current=pins["target"],
                entry=str(project / instance(pins)["entry"]),
                next="配置 Host 后只读复核连接",
            )
        if action == "upgrade":
            return package_upgrade(project, opt, status, pins, point)
        if action == "rollback":
            return package_rollback(project, opt, status, pins, record, point)
        require(action == "uninstall", "入口无效")
        if not (project / INSTANCE).exists():
            origin(project)
            return uninstall(project, opt, status)
        names = package_files(project, original_pins(pins))
        for path in opt["workspaces"] + opt["states"]:
            require(separate(directory(path), project / ".venv"), "环境归属不明")
        stopped_data([directory(path) for path in opt["workspaces"] + opt["states"]] + [project])
        idle(project)
        check_program(project, names)
        if (project / ".venv").is_dir():
            files, dirs = environment_files(project / ".venv")
            for file in files:
                file.unlink()
            for directory_path in dirs:
                directory_path.rmdir()
        for name in names:
            (project / name).unlink()
        finish(status, action, restart=False, next="保留配置、工作区、独立工具及备份。")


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
        elif status["switched"] == "partial":
            hint += "已部分还原，保持停服，按本次 record.json 执行 rollback.ps1。"
        elif status["switched"] or code in ("RECORD_INVALID", "OLD_ENV_MISSING"):
            hint += "保持停服，保留备份和环境，联系维护者恢复。"
        else:
            hint += "未切换，排除故障后重试。"
        if detail.startswith(("安全模式", "请核对正式", "含私有内容", "切换会覆盖", "存在特殊")):
            hint = detail + "。" + hint
        if status.get("action") == "rollback" and not status["switched"]:
            hint = PROBE["HINTS"][code] + " 请保持停服，使用本次备份核实现场，必要时联系维护者。"
            if code == "RECOVERY_MISSING":
                hint = "保持停服，核对原解释器并补齐本次备份的恢复材料后，用同一记录显式回滚。"
        if status.get("action") == "install":
            hint = PROBE["HINTS"][code] + " 仅清理本次部分安装，核对目录后重试。"
        if status.get("action") == "install" and detail.startswith("请核对正式"):
            hint = detail + "。未写入目标。"
        if status.get("action") == "install" and code == "NOT_EMPTY":
            hint = PROBE["HINTS"][code]
        if status.get("stage") == "准备首装依赖":
            hint = "未写入目标，请检查依赖来源、网络和缓存，备齐依赖后按原命令首装。"
        if status.get("action") == "diagnose":
            hint = PROBE["HINTS"][code] + " 未执行修复，请按现有记录核对实例及恢复材料。"
        if status.get("action") == "uninstall":
            hint = (
                detail + "。"
                if detail.startswith(("请先停止关联 Host", "环境归属", "卸载路径"))
                else ""
            ) + "请核对文件归属和占用，保留用户数据与恢复材料。"
        if code == "PENDING":
            hint = PROBE["HINTS"][code]
        status.update(restart=False)
        if status.get("record"):
            record = Path(status["record"])
            if record.is_file():
                try:
                    data = json.loads(record.read_text("utf8"))
                    data.update(
                        failure_stage=status["stage"],
                        last_completed=status.get("last_completed", 0),
                    )
                    atomic(record, data)
                except (OSError, ValueError):
                    status.update(record_write="失败")
        if status.get("backup_id"):
            status["record_location"] = "BackupRoot/" + status["backup_id"] + "/record.json"
        status.pop("record", None)
        status.pop("backup", None)
        stream = sys.stdout if sys.argv[2:] == ["--entry"] else sys.stderr
        print(json.dumps(dict(status, code=code, recovery=hint), ensure_ascii=False), file=stream)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
