"""Inno PythonDirect bridge. Standard library only, including under -I -B -S."""

import argparse
import base64
import hashlib
import json
import ntpath
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
import uuid
import zipfile
from contextlib import closing
from pathlib import Path, PureWindowsPath

PROJECT = "ecommerce-image-replicator-mcp"
REPO = "tsyecommercialdesigner-cloud/" + PROJECT
HERE = Path(__file__).resolve().parent
EVIDENCE = "release-evidence.json"


def require(ok, message="维护材料不匹配，请重新核对本版本的安装入口和配套文件。"):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_signature(data, signature, modulus):
    """Verify RSA-3072/SHA256 using Windows CNG in the isolated interpreter."""
    import ctypes as ct
    import struct

    require(len(modulus) == len(signature) == 384)
    api = ct.WinDLL("bcrypt.dll", winmode=0x800)
    provider, key = ct.c_void_p(), ct.c_void_p()
    # BCRYPT_RSAPUBLIC_BLOB, public exponent 65537.
    blob = struct.pack("<6I", 0x31415352, 3072, 3, 384, 0, 0) + b"\x01\x00\x01" + modulus
    algorithm = ct.c_wchar_p("SHA256")
    require(api.BCryptOpenAlgorithmProvider(ct.byref(provider), "RSA", None, 0) == 0)
    try:
        require(
            api.BCryptImportKeyPair(
                provider, None, "RSAPUBLICBLOB", ct.byref(key), blob, len(blob), 0
            )
            == 0
        )
        try:
            require(
                api.BCryptVerifySignature(
                    key,
                    ct.byref(algorithm),
                    hashlib.sha256(data).digest(),
                    32,
                    signature,
                    len(signature),
                    2,
                )
                == 0,
                "正式发行记录签名不符，已停止。",
            )
        finally:
            api.BCryptDestroyKey(key)
    finally:
        api.BCryptCloseAlgorithmProvider(provider, 0)


def online_record(tag):
    url = f"https://github.com/{REPO}/releases/download/{tag}/release-record.json"
    try:
        with urllib.request.urlopen(url, timeout=45) as response:
            require(response.url.startswith("https://"))
            raw = response.read(65537)
        require(len(raw) <= 65536)
        envelope = json.loads(raw)
        pins = envelope["record"]
        data = json.dumps(pins, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        modulus = read(HERE / "verification.json")["modulus"]
        verify_signature(data, bytes.fromhex(envelope["signature"]), bytes.fromhex(modulus))
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", pins["published"]))
        require(
            all(
                type(pins["publication"][k]) is int and pins["publication"][k] > 0
                for k in ("run_id", "attempt")
            )
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError("无法取得或验证正式发行记录，请核对网络和固定版本，已停止。") from exc
    return pins, data


def confirmation(embedded, launcher, mode="offline"):
    if "published" in embedded:
        return HERE / "release.json", embedded
    tag = embedded["tag"]
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag))
    online = (
        mode == "online"
        and launcher.name != "Maintenance.exe"
        and version_tuple(tag[1:]) >= (0, 1, 16)
    )
    if online:
        pins, data = online_record(tag)
        path = HERE / "verified.json"
    else:
        if launcher.name == "Maintenance.exe":
            path = checked(launcher.parent / "release.json")
        else:
            path = checked(
                Path(os.environ["LOCALAPPDATA"]) / PROJECT / "releases" / tag / "release.json"
            )
        require(path.is_file(), "请联系维护者，先通过独立渠道配置此版本的正式发行记录。")
        pins = read(path)
    require(all(pins[k] == value for k, value in embedded.items()))
    require(pins["format"] == 3 and pins["published"] and pins["publication"])
    require(
        pins["installer"]
        == dict(
            name=f"{PROJECT}-{tag[1:]}-win-x64.exe",
            size=launcher.stat().st_size,
            sha256=digest(checked(launcher)),
        )
    )
    if online:
        path.write_bytes(data)
    return path, pins


def inputs():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=("online", "offline"))
    parser.add_argument("--entry-version", required=True)
    for name in ("launcher", "runtime-archive", "maintenance-archive"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    runtime = read(HERE / "runtime.json")
    require(args.runtime_archive.name == runtime["name"])
    require(digest(args.runtime_archive) == runtime["sha256"])
    with zipfile.ZipFile(args.maintenance_archive) as z:
        for name in z.namelist():
            require(z.read(name) == (HERE / name).read_bytes())
    args.confirmation, pins = confirmation(read(HERE / "release.json"), args.launcher, args.mode)
    require(pins["repository"] == REPO and pins["platform"] == "windows-x86_64")
    require(pins["published"] and pins["tag"] == "v" + args.entry_version)
    return args, pins


def checked(path):
    require(
        path.is_absolute()
        and not path.drive.startswith("\\\\")
        and path != Path(path.anchor)
        and ".." not in path.parts,
        "请指定非根目录的本地绝对路径。",
    )
    for item in (path, *path.parents):
        require(not item.is_symlink() and not item.is_junction(), "请核实链接或挂载目录。")
    return path


def identity(project):
    return hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()


def location(project, tag):
    checked(project)
    home = checked(project.parent / (".eir-" + identity(project)[:16]) / tag)
    require(not home.is_relative_to(project), "请分开应用与维护目录。")
    return home


def copy_checked(src, dest, expected):
    checked(dest)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            part = Path(tmp) / "input"
            shutil.copyfile(src, part)
            require(digest(part) == expected)
            part.rename(dest)
    require(digest(dest) == expected, "本地材料与入口不符，请保留现场并核实版本。")


def fetch(url, target, expected):
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        part = Path(tmp) / "download"
        with urllib.request.urlopen(url, timeout=90) as response, part.open("xb") as out:
            require(response.url.startswith("https://"))
            shutil.copyfileobj(response, out)
        require(digest(part) == expected)
        part.rename(target)


def materialize(pins, origin, files, online):
    """The build-verified record, never a downloaded manifest, determines names and hashes."""
    files.mkdir(exist_ok=True)
    items = {p["name"]: p["sha256"] for p in pins["packages"]}
    items[EVIDENCE] = pins["evidence_sha256"]
    for name, expected in items.items():
        require(re.fullmatch(r"[\w.-]+", name) and name not in {".", ".."})
        dest = checked(files / name)
        if dest.exists():
            require(digest(dest) == expected)
        elif (origin / name).is_file():
            copy_checked(origin / name, dest, expected)
        else:
            require(online, "离线材料缺失，请准备同版本 files 目录。")
            fetch(
                f"https://github.com/{REPO}/releases/download/{pins['tag']}/{name}", dest, expected
            )
    return files / f"{PROJECT}-{pins['tag'][1:]}-windows.zip"


def tools_from(archive, tools, create):
    """Only the pinned ZIP may supply executable files. Never merge a partial tool tree."""
    checked(tools)
    with zipfile.ZipFile(archive) as z:
        members = {}
        for info in z.infolist():
            name = PureWindowsPath(info.filename)
            require(not name.drive and not name.root and not info.is_dir() and name.parts)
            require(not stat.S_ISLNK(info.external_attr >> 16) and name not in members)
            require(
                all(
                    p not in {"..", "."}
                    and ":" not in p
                    and p == p.rstrip(". ")
                    and not (
                        ntpath.isreserved(p)
                        if hasattr(ntpath, "isreserved")
                        else PureWindowsPath(p).is_reserved()
                    )
                    for p in name.parts
                )
            )
            members[name] = info
        if not tools.exists():
            require(create, "独立工具缺失，请先核实原版和恢复材料。")
            with tempfile.TemporaryDirectory(dir=tools.parent) as tmp:
                stage = Path(tmp) / "tools"
                z.extractall(stage)
                # Windows may briefly hold newly extracted files. Never replay maintenance.
                for delay in (0.05, 0.15, 0.3, 0):
                    try:
                        stage.rename(tools)
                        break
                    except PermissionError as exc:
                        if getattr(exc, "winerror", None) != 5 or tools.exists() or not delay:
                            raise
                        time.sleep(delay)
        actual = set()
        for path in tools.rglob("*"):
            require(not path.is_symlink() and not path.is_junction())
            # Same exception as start_windows.ps1 for the interpreter's own bytecode.
            if path.parent.name == "__pycache__" and path.suffix == ".pyc":
                continue
            if path.is_file():
                actual.add(PureWindowsPath(path.relative_to(tools)))
        require(actual == members.keys(), "私有工具目录内容不符，已停止。")
        for name, info in members.items():
            with z.open(info) as stream:
                require(digest(tools / name) == hashlib.file_digest(stream, "sha256").hexdigest())


def prepare(args, pins, project):
    home = location(project, pins["tag"])
    home.mkdir(parents=True, exist_ok=True)
    binding = checked(home / "instance.txt")
    if not binding.exists():
        with binding.open("x", encoding="utf8") as out:
            out.write(str(project))
    require(binding.read_text("utf8") == str(project))
    for source, name in [
        (args.launcher, "Maintenance.exe"),
        (args.runtime_archive, args.runtime_archive.name),
        (getattr(args, "confirmation", HERE / "release.json"), "release.json"),
    ]:
        copy_checked(source, home / name, digest(source))
    files = checked(home / "files")
    archive = materialize(pins, args.launcher.parent / "files", files, args.mode == "online")
    tools_from(archive, home / "tools", True)
    return home


def existing(args, pins, project):
    home = location(project, pins["tag"])
    require((home / "Maintenance.exe").is_file(), "请从该实例原维护目录执行检查或恢复。")
    for path, original in [
        (home / "release.json", getattr(args, "confirmation", HERE / "release.json")),
        (home / args.runtime_archive.name, args.runtime_archive),
        (home / "Maintenance.exe", args.launcher),
    ]:
        require(digest(checked(path)) == digest(original))
    files = checked(home / "files")
    archive = files / f"{PROJECT}-{pins['tag'][1:]}-windows.zip"
    for item in pins["packages"]:
        require(digest(checked(files / item["name"])) == item["sha256"])
    require(digest(checked(files / EVIDENCE)) == pins["evidence_sha256"])
    tools_from(archive, home / "tools", False)
    return home


def inspect(project, home, pins):
    """Report hints only. The packaged core checks ownership and locks before every write."""
    checked(project)
    lock = checked(project.parent / (identity(project) + ".lock"))
    pending = lock.read_text("utf8") if lock.is_file() else ""
    records = []
    for path in checked(home / "backups").glob("replicator-*/record.json"):
        row = read(checked(path))
        if row["project"] == str(project) and row["stage"] == "complete":
            records.append(path)
    if pending:
        return "存在未完成操作，保持停服", {"recover": "核对中断记录"}, [checked(Path(pending))]
    actions = {}
    marker = checked(project / ".eir-install.json")
    git = checked(project / ".git")
    if marker.is_file() and not git.exists():
        current = read(marker)
        label = "受管包 " + current["version"]
        if current["source"] != "windows" or current["entry"] != ".venv/Scripts/python.exe":
            return "未知安装来源", {}, []
        if version_tuple(current["version"]) < version_tuple(pins["tag"][1:]):
            actions["upgrade"] = "升级"
    elif git.is_dir() and not marker.exists():
        label = "Git 安装"
        config = checked(project / "pyproject.toml")
        if config.is_file():
            metadata = tomllib.loads(config.read_text("utf8"))["project"]
            require(metadata["name"] == PROJECT, "该目录属于其他项目。")
            version = metadata["version"]
            label += " " + version
            if version_tuple(version) < version_tuple(pins["tag"][1:]):
                actions["upgrade"] = "升级"
    elif not project.exists() or not any(project.iterdir()):
        if not records:
            return "尚未安装", {"install": "安装"}, []
        label = "安装目录缺失，保持停服"
    else:
        return "目录归属不明，请联系维护者", {}, []
    if (marker.is_file() or git.is_dir()) and (home / "tools").is_dir():
        actions["verify"] = "检查安装"
        actions["uninstall"] = "卸载程序并保留数据"
    if records:
        actions["rollback"] = "按原记录回滚"
    return label, actions, records


def version_tuple(version):
    require(re.fullmatch(r"\d+\.\d+\.\d+", version))
    return tuple(map(int, version.split(".")))


def recovery(record, project, home, pins):
    row = read(checked(record))
    require(
        record.parent.parent == home / "backups"
        and record.name == "record.json"
        and row["format"] == 4
        and row["project"] == str(project)
        and row["tool"] == str(home / "tools")
        and row["target"] == pins["target"]
        and row["backup_id"] == record.parent.name
        and row.get("verified") is True
        and row["stage"] in ("complete", "switching", "installing"),
        "请从原维护入口核实中断状态和对应记录，禁止重新升级。",
    )
    return row


def receipt(options, pins, result, home, operation):
    """One synchronous child, one response. Never parse a success string in a log."""
    require(result.returncode == 0, "维护未通过，请保持停服，核对现场及恢复记录。")
    row = json.loads(result.stdout)
    action = options["action"]
    project = Path(options["project"])
    require(
        row["status"] == "passed"
        and row["stage"] == "完成"
        and row["action"] == action
        and row["project"] == str(project)
        and row["tool_version"] == pins["tag"]
        and not row.get("code")
        and (action != "install" or row.get("restart", True) is True)
    )
    marker = action.upper() + "_OK"
    version = row.get("version")
    backup = row.get("backup_id")
    if action in ("upgrade", "rollback"):
        require(
            row["restart"] is True
            and row["last_completed"] == 8
            and row["backup_verified"] is True
            and re.fullmatch("replicator-[a-f0-9]{32}", backup)
        )
        record = home / "backups" / backup / "record.json"
        saved = read(checked(record))
        require(
            saved["project"] == str(project)
            and saved["backup_id"] == backup
            and saved["tool"] == str(home / "tools")
            and saved["target"] == pins["target"]
        )
        if action == "upgrade":
            require(
                saved["stage"] == "complete"
                and row["record"] == str(record)
                and row["target"] == pins["target"]
                and row["source"] == saved["source"]
            )
            version = pins["tag"][1:]
            marker += f" {pins['tag']} {pins['target']} {backup}"
        else:
            require(
                str(record) == options["record"]
                and saved["stage"] == "rolled_back"
                and version == saved["version"]
            )
            marker += f" {saved['source']} {backup}"
    elif action == "install":
        require(
            row["current"] == pins["target"]
            and version == pins["tag"][1:]
            and Path(row["entry"]) == project / ".venv/Scripts/python.exe"
        )
    elif action == "diagnose":
        require(row["checks"]["protocol"] == row["checks"]["dependencies"] == "通过")
        marker_file = project / ".eir-install.json"
        if marker_file.is_file():
            current = read(marker_file)
            require((version, row["current"]) == (current["version"], current["commit"]))
        else:
            require(version and row["current"])
    else:
        require(action == "uninstall" and row["restart"] is False)
    require(row["marker"] == marker)
    restart = action in ("install", "upgrade", "rollback")
    return dict(
        schema_version="1.1",
        project_id=PROJECT,
        adapter=PROJECT,
        action="verify" if action == "diagnose" else action,
        instance_id=identity(project),
        operation_id=backup or operation,
        backup_id=backup,
        status="succeeded",
        stage=row["stage"],
        actual_version=version,
        restart_allowed=restart,
        marker=marker,
        next_action="重新连接 Host，复核工具和旧任务。"
        if restart
        else row.get("next", "检查已结束，请核对 Host 配置。"),
        verification=dict(local="passed", host="pending", provider="not_tested"),
    )


def previous_record(commit):
    for path in HERE.glob("previous-*.json"):
        if read(path)["target"] == commit:
            return path
    raise ValueError("未找到匹配原版的可信记录，请保留原安装并联系维护者。")


def run_core(
    args,
    pins,
    project,
    action,
    *,
    workspaces=(),
    states=(),
    overwrite=False,
    record=None,
    empty=False,
):
    home = location(project, pins["tag"])
    require(action in {"install", "upgrade", "verify", "rollback", "uninstall"})
    require(not overwrite or action == "upgrade")
    require((action == "rollback") == bool(record))
    options = dict(
        action="diagnose" if action == "verify" else action,
        project=str(project),
        workspaces=list(workspaces),
        states=list(states),
    )
    operation = uuid.uuid4().hex
    if record:
        operation = recovery(record, project, home, pins)["backup_id"]
        options.update(record=str(record))
    if action == "upgrade":
        require(bool(workspaces) != empty, "请确认工作区范围。")
        options.update(backup=str(home / "backups"), overwrite=overwrite, empty=empty)
    write = action in ("install", "upgrade")
    if write:
        options.update(tag=pins["tag"], commit=pins["target"])
        for raw in (*workspaces, *states):
            root = checked(Path(raw))
            require(
                not root.is_relative_to(home) and not home.is_relative_to(root),
                "维护目录与数据目录重叠，请核对实例。",
            )
        prepare(args, pins, project)
    else:
        existing(args, pins, project)
    tools = home / "tools"
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("REPLICATOR_", "UV_", "ZHENZHEN_"))
    }
    env.update(
        REPLICATOR_BUNDLE=str(tools),
        REPLICATOR_RELEASE_RECORD=str(home / "release.json"),
        REPLICATOR_RELEASE_FILES=str(home / "files"),
        UV_CACHE_DIR=str(home / "cache"),
    )
    marker = project / ".eir-install.json"
    prior = None
    if action != "rollback" and marker.is_file() and read(marker)["commit"] != pins["target"]:
        prior = previous_record(read(marker)["commit"])
    elif record and (old := read(record)["old"]) and old != pins:
        prior = previous_record(old["target"])
        require(read(prior) == old)
    if prior:
        env["REPLICATOR_PREVIOUS"] = str(prior)
    if not write or args.mode == "offline":
        env["UV_OFFLINE"] = "1"
        if write:
            cache = checked(args.launcher.parent / "cache")
            if cache.is_dir():
                env.update(UV_CACHE_DIR=str(cache), REPLICATOR_OFFLINE_CACHE=str(cache))
    payload = base64.b64encode(json.dumps(options).encode()).decode()
    result = subprocess.run(
        [
            tools / "private/python/python.exe",
            "-I",
            "-B",
            "-X",
            "utf8",
            tools / "scripts/maintenance.py",
            payload,
            "--entry",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf8",
        errors="replace",
        cwd=tools,
        env=env,
        timeout=3600,
    )
    if result.returncode:
        failed = json.loads(result.stdout)
        require(failed.get("status") != "passed" and failed.get("action") == options["action"])
        require(failed.get("project", str(project)) == str(project))
        return dict(
            schema_version="1.1",
            project_id=PROJECT,
            adapter=PROJECT,
            instance_id=identity(project),
            action=action,
            operation_id=operation,
            backup_id=failed.get("backup_id"),
            status="recovery_required"
            if failed.get("switched") or failed.get("code") == "PENDING"
            else "failed",
            error_code=failed["code"],
            stage=failed["stage"],
            actual_version=None,
            restart_allowed=False,
            next_action="请保持停服，从原维护入口核对本次记录并选择回滚。"
            if failed.get("switched") and action == "upgrade"
            else failed["recovery"],
        )
    return receipt(options, pins, result, home, operation)


def ask_paths(label):
    values = []
    while raw := input(f"逐行输入{label}绝对路径，空行结束 > ").strip().strip('"'):
        path = checked(Path(raw))
        require(path.is_dir(), "目录不存在，请核对路径。")
        values.append(str(path))
    return values


def suggested_workspaces(project):
    """Read hints only. The core verifies the full scope again before backup."""
    db = checked(project / ".replicator/task-registry.sqlite")
    if not db.is_file():
        return []
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
            rows = con.execute("SELECT value FROM records WHERE kind='binding'")
            roots = {checked(Path(json.loads(row[0])["workspace"])) for row in rows}
            require(all(root.is_dir() for root in roots))
            return sorted(map(str, roots))
    except (ValueError, KeyError, TypeError, sqlite3.Error, OSError):
        print("无法完整识别工作区，请核对后手动输入。")
        return []


def configure_key(project: Path, *, first: bool) -> int:
    """Keep all credential input in the verified instance's interactive console."""
    try:
        python = checked(project / ".venv/Scripts/python.exe")
        code = subprocess.run(
            [
                python,
                "-I",
                "-B",
                "-m",
                "image_replicator.key_setup",
                "install" if first else "manage",
            ],
            cwd=project,
        ).returncode
    except KeyboardInterrupt:
        print("密钥配置中断，写入状态未确认。请在 Maintenance.exe 中重新核对。")
        return 3
    except (OSError, ValueError):
        code = 1
    if code and code != 3:
        print("已跳过配置。" if code == 2 else "密钥配置未通过。")
        print("可稍后在 Maintenance.exe 中配置。未配置时仍可只读查询。")
    return code


def choose(args, pins):
    default = Path(os.environ["LOCALAPPDATA"]) / "Programs" / PROJECT
    if args.launcher.name == "Maintenance.exe":
        project = checked(Path((args.launcher.parent / "instance.txt").read_text("utf8")))
        require(location(project, pins["tag"]) == args.launcher.parent)
    else:
        common = Path("D:/MCP") / PROJECT
        found = [
            p
            for p in (default, common)
            if (p / ".eir-install.json").is_file()
            or ((p / ".git").is_dir() and (p / "pyproject.toml").is_file())
        ]
        if len(found) == 1:
            default = found[0]
        if len(found) > 1:
            print("检测到多个实例，请输入原安装目录。", *found, sep="\n")
            raw = input("完整路径，回车取消 > ").strip().strip('"')
            if not raw:
                return None
        else:
            raw = input(f"输入安装目录（升级请选原目录），回车使用 {default} > ").strip().strip('"')
        project = checked(Path(raw) if raw else default)
    home = location(project, pins["tag"])
    label, actions, records = inspect(project, home, pins)
    print(f"安装位置 {project}\n当前状态 {label}\n目标 {pins['tag']}  来源 {args.mode}")
    if not actions:
        print("没有可用的变更操作，请从原版维护入口执行检查，归属不明时联系维护者。")
        return None
    if args.launcher.name == "Maintenance.exe" and "verify" in actions:
        marker = project / ".eir-install.json"
        if marker.is_file() and read(marker)["commit"] == pins["target"]:
            actions["key"] = "配置或更换 API Key"
    print("维护入口", home / "Maintenance.exe")
    for index, title in enumerate(actions.values(), 1):
        print(index, title)
    selected = input("输入序号，回车取消 > ").strip()
    if not selected:
        return None
    require(selected in map(str, range(1, len(actions) + 1)), "未识别所选操作。")
    action = list(actions)[int(selected) - 1]
    if action == "key":
        print("正在离线检查当前实例。只有明确确认后才会写入密钥。")
        result = run_core(args, pins, project, "verify")
        if result["status"] != "succeeded":
            return result
        require(result["actual_version"] == pins["tag"][1:], "请使用当前版本的维护入口。")
        code = configure_key(project, first=False)
        if code == 2:
            result["next_action"] = "已取消密钥配置，原配置保持不变。"
            return result
        require(code != 3, "API Key 写入状态未确认，请重新核对本实例的配置。")
        require(code == 0, "API Key 尚未确认，请保留现有配置。")
        result["next_action"] = "本地配置已核对。请重新连接对应的 MCP。"
        return result
    options = {}
    if action in ("recover", "rollback"):
        for n, path in enumerate(records, 1):
            print(n, path)
        pick = input("选择本次升级记录序号 > ").strip()
        require(pick in map(str, range(1, len(records) + 1)), "未选中有效记录。")
        path = records[int(pick) - 1]
        row = recovery(path, project, home, pins)
        print("将离线恢复本次原版", row["version"], "保留新增数据。")
        action = "rollback"
        options["record"] = path
    if action in ("upgrade", "uninstall"):
        hints = suggested_workspaces(project)
        if hints:
            print("已识别的工作区", *hints, sep="\n")
        extra = ask_paths("补充工作区，已完整则直接回车，" if hints else "全部工作区")
        options["workspaces"] = list(dict.fromkeys(hints + extra))
        options["states"] = ask_paths("自定义状态根")
    if action == "upgrade":
        print("本次备份目录", home / "backups")
        print("工作区", *options["workspaces"], sep="\n")
        print("自定义状态根", *options["states"], sep="\n")
        if not options["workspaces"]:
            require(input("确认没有任何工作区请输入 NONE > ") == "NONE", "未确认数据范围。")
            options["empty"] = True
        mode = input("安全升级请回车。维护者仅在获准覆盖源码且需要备份时输入 OVERWRITE > ")
        require(mode in ("", "OVERWRITE"), "未识别升级模式。")
        options["overwrite"] = bool(mode)
    if action != "verify":
        print("请先停止本实例所有 Host 写入。维护及恢复目录", home)
    title = "备份并覆盖升级" if options.get("overwrite") else actions.get(action, "按所选记录回滚")
    if input(f"确认执行「{title}」请输入 YES，其他输入取消 > ") != "YES":
        return None
    result = run_core(args, pins, project, action, **options)
    if action == "install" and result["status"] == "succeeded":
        print("安装已通过。现在检查本机 API Key。")
        configure_key(project, first=True)
    return result


def main():
    try:
        if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf8")
        args, pins = inputs()
        result = choose(args, pins)
        if result is None:
            print("已取消，未执行维护。")
            return 1
        print(
            "安装检查" if result["action"] == "verify" else result["stage"],
            "已通过" if result["status"] == "succeeded" else "未通过",
            result["actual_version"] or "",
            result.get("error_code", ""),
        )
        if result.get("backup_id"):
            print("备份", result["backup_id"])
        print(result["next_action"])
        print("Host 尚未复核，未调用供应商。")
        return 0 if result["status"] == "succeeded" else 1
    except (EOFError, KeyboardInterrupt):
        print("操作中断，请先确认现场，不要重试写入。")
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
    ) as exc:
        if type(exc) is ValueError:
            print(str(exc))
        print("维护未通过，请保持停服，核实材料、目录和原记录，必要时联系维护者。")
    finally:
        if sys.stdin.isatty() and (
            "args" in locals() or "--mode" in sys.argv and "online" in sys.argv
        ):
            input("回车退出。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
