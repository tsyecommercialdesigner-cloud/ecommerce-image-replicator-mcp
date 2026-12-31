"""Parse examples without evaluating them. All validation errors are redacted."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import unquote

import verify_release as vr
import yaml
from check_secrets import private_content
from ci_policy import SHELLS, bash_path, code_blocks
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PARSERS = {"toml": tomllib.loads, "json": json.loads, "yaml": yaml.safe_load}
SERVICE = "ecommerce-image-replicator"
INSTALL = "D:/MCP/" + vr.PACKAGE

PS = r"""
$text=[Console]::In.ReadToEnd()
foreach ($block in ($text | ConvertFrom-Json)) {
  $errors=$null
  $null=[System.Management.Automation.Language.Parser]::ParseInput($block,[ref]$null,[ref]$errors)
  if($errors.Count){exit 1}
}
"""


def need(ok, line, rule):
    if not ok:
        raise ValueError(f"MANUAL.md:{line} 请核对{rule}")


def parse_shell(lang, code, line, document="MANUAL.md"):
    if lang == "powershell":
        command = ["pwsh", "-NoProfile", "-NonInteractive", "-Command", PS]
        code = json.dumps([code])
    else:
        shell = shutil.which("zsh") if lang == "zsh" else None
        if lang == "zsh" and not shell:
            need(os.name == "nt", line, "Zsh 依赖")
            print("Windows: Zsh examples checked for Bash-compatible syntax only")
        command = [shell or bash_path(), "-n"]
        if shell:
            command.insert(1, "-f")
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV")}
    rc = subprocess.run(
        command, input=code.encode(), capture_output=True, timeout=20, env=env
    ).returncode
    if rc:
        raise ValueError(f"{document}:{line} 请核对{lang} 命令语法")


def check_readme(text: str) -> None:
    """Parse README examples using the same syntax checks as the manual, without execution."""
    for lang, body, line in code_blocks(text):
        if lang in SHELLS:
            parse_shell(lang, body, line, "README.md")
        elif lang in CONFIG_PARSERS:
            try:
                CONFIG_PARSERS[lang](body)
            except (ValueError, yaml.YAMLError):
                raise ValueError(f"README.md:{line} 请核对{lang} 示例") from None


def provenance(tag, sha, head, git):
    need(git("rev-parse", "refs/tags/" + tag + "^{commit}") == sha, 1, "正式标签")
    base = git("merge-base", sha, head)
    if base != sha:
        parents = git("show", "-s", "--format=%P", sha).split()
        need(
            len(parents) == 2
            and git("merge-base", parents[1], head) == parents[1]
            and git("rev-parse", parents[1] + "^{tree}") == git("rev-parse", sha + "^{tree}"),
            1,
            "发布来源",
        )


def release_links(section):
    """Use resolved destinations, never link labels, titles or unused definitions."""
    for block in MarkdownIt("commonmark").parse(section):
        in_link = False
        for token in block.children or ():
            if token.type == "link_open":
                in_link = True
                yield token.attrGet("href")
            elif token.type == "link_close":
                in_link = False
            elif token.type == "text" and not in_link:
                yield from re.findall(r"(?<![^\s|])https://[^\s|]+", token.content)


def published(section, tag, sha):
    def git(*args):
        return (
            subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)
            .decode()
            .strip()
        )

    provenance(tag, sha, "HEAD", git)
    info, date = vr.official(tag, sha)
    need(info["target"] == sha, 1, "发行目标")
    # The official evidence exists before the separate release-notes PR.
    if section is None:
        return
    need(datetime.datetime.fromisoformat(date).tzinfo and date in section, 1, "发布时间及时区")
    links = set(release_links(section))
    need("https://github.com/" + vr.REPO + "/releases/tag/" + tag in links, 1, "Release 链接")
    for job in vr.verification_jobs(info):
        need(
            f"https://github.com/{vr.REPO}/actions/runs/{job['run_id']}/job/{job['job_id']}"
            in links,
            1,
            "验证作业",
        )
    for item in [*info["packages"], *([info["installer"]] if "installer" in info else [])]:
        need(
            f"{item['name']} | {item['size']} | {item['sha256']}" in section,
            1,
            "发行包、字节数和摘要",
        )
    need(
        all(
            word in section
            for word in ("Windows", "Linux", "Host", "安装", "回滚", "本地", "CI", "业务", sha)
        ),
        1,
        "验收范围",
    )


def material(name: str, revision: str | None) -> str:
    """Read historical inputs from the checked tag without switching the worktree."""
    if revision is None:
        return (ROOT / name).read_text("utf8")
    try:
        return subprocess.check_output(
            ["git", "show", f"{revision}:{name}"], cwd=ROOT, stderr=subprocess.PIPE
        ).decode()
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"MANUAL.md:1 缺少对应标签材料 {name}") from exc


def check_examples(text, revision=None):
    templates = {"toml": "codex.toml", "json": "claude-code.json", "yaml": "dsh.cordis.patch.yml"}
    service = json.loads(material(".mcp.json.example", revision))["mcpServers"][SERVICE]
    command = INSTALL + "/.venv/Scripts/python.exe"
    prefix = ["-I", "-B"]
    # Only the historical tag's own template may still use the old uv invocation.
    if revision and service["command"] == "uv":
        command = "uv"
        prefix = ["--directory", INSTALL, "run", "--no-sync", "python"]
    expected = [*prefix, "-m", "image_replicator", "--project-root", INSTALL]
    need(
        service["command"].replace("\\", "/") == command
        and [x.replace("\\", "/") for x in service["args"]] == expected,
        1,
        "启动模板",
    )
    calls = []
    for lang, body, line in code_blocks(text):
        if lang == "powershell":
            parse_shell(lang, body, line)
            calls.append((body.strip().replace("\\", "/"), line + 1))
            continue
        need(lang in templates, line, "每种配置仅一份，命令使用 PowerShell")
        try:
            parse = CONFIG_PARSERS[lang]
            data = parse(body)
            template = "docs/hosts/" + templates.pop(lang)
            need(data == parse(material(template, revision)), line, "模板")
            if lang == "yaml":
                config = data[0]["insert"][0]["config"]
                need(
                    config["serverName"] == SERVICE
                    and config["transport"] == "stdio"
                    and all("[::1]" not in config["env"][k] for k in ("NO_PROXY", "no_proxy")),
                    line,
                    "DSH 旁路",
                )
            else:
                config = data["mcp_servers" if lang == "toml" else "mcpServers"][SERVICE]
            need(all(config[k] == v for k, v in service.items()), line, "服务参数")
        except (ValueError, KeyError, IndexError, TypeError, yaml.YAMLError):
            raise ValueError(f"MANUAL.md:{line} 请核对 {lang} 配置或模板") from None
    need(not templates, 1, "TOML、JSON、YAML 配置")
    return calls


def check_calls(calls, tag, sha):
    need(len(calls) == 6, 1, "工具获取和五个维护入口")
    (clone, line), *calls = calls
    need(
        f"$ExpectedCommit = '{sha}'" in clone
        and f"$Tools = 'D:/MCP-tools/replicator-{tag}'" in clone
        and f"git clone --branch {tag} --single-branch https://github.com/{vr.REPO} $Tools"
        in clone.splitlines()
        and "git -C $Tools rev-parse HEAD" in clone
        and "$ActualCommit -ne $ExpectedCommit" in clone
        and "git -C $Tools status --porcelain" in clone,
        line,
        "固定工具版本及提交",
    )
    tools = f"D:/MCP-tools/replicator-{tag}/scripts"

    def action(name, suffix=""):
        return re.escape(f"& '{tools}/{name}.ps1' -ProjectDir '{INSTALL}'" + suffix)

    install = action("install", f" -Tag {tag} -ExpectedCommit '{sha}'")
    upgrade = re.escape(
        f"& '{tools}/upgrade.ps1' -ProjectDir '{INSTALL}' -Tag {tag} -ExpectedCommit '{sha}'"
    )
    upgrade += r" -BackupRoot '[A-Za-z]:/[^'\n]+' -Workspace '[A-Za-z]:/[^'\n]+'"
    rollback = re.escape(f"& '{tools}/rollback.ps1' -ProjectDir '{INSTALL}'")
    rollback += r" -Record \(Read-Host '[^'\n]+'\)"
    for (cmd, line), form, title in zip(
        calls,
        (
            install,
            upgrade,
            action("diagnose"),
            rollback,
            action("uninstall"),
        ),
        ("首装", "安全升级", "诊断", "回滚", "卸载"),
        strict=True,
    ):
        need(re.fullmatch(form, cmd), line, title + "脚本、必填参数及允许的开关")


def check_windows_calls(text: str) -> None:
    """Check the five inline package commands in operation order, without running them."""
    target = " -Tag $trusted.tag -ExpectedCommit $trusted.target"
    expected = [
        "install -ProjectDir $app" + target,
        "upgrade -ProjectDir $app -BackupRoot $backup -Workspace $workspace -StateDir $state"
        + target,
        "diagnose -ProjectDir $app",
        "rollback -ProjectDir $app -Record $record",
        "uninstall -ProjectDir $app",
    ]
    commands = [
        (number, command)
        for number, line in enumerate(text.splitlines(), 1)
        for command in re.findall(r"`(& \$launcher[^`]*)`", line)
    ]
    need(len(commands) == len(expected), 1, "Windows 包五个维护入口")
    for (line, command), suffix in zip(commands, expected, strict=True):
        need(
            command == "& $launcher @verified -Action " + suffix,
            line,
            "Windows 包 " + suffix.split()[0] + " 操作及必填参数",
        )


def check_links(document: Path, source: str, manual: str) -> None:
    for link in release_links(source):
        if link.startswith(("https://", "http://")):
            continue
        line = source.count("\n", 0, max(0, source.find(link))) + 1
        name, _, anchor = unquote(link).partition("#")
        path = document.parent / name if name else document
        if not path.exists():
            raise ValueError(f"{document.name}:{line} 请核对本地链接")
        if anchor and path.suffix.lower() == ".md":
            target = (
                manual
                if path in (document, ROOT / "MANUAL.md") and path.name == "MANUAL.md"
                else path.read_text("utf8")
            )
            titles = re.findall(r"^#{1,6} (.+)$", target, re.M)
            if not any(
                re.sub(r"[^\w -]", "", t).lower().replace(" ", "-") == anchor.lower()
                for t in titles
            ):
                raise ValueError(f"{document.name}:{line} 请核对文档锚点")


def validate(text, level, *, document=None, offline=False):
    document = document or ROOT / "MANUAL.md"
    copy = document != ROOT / "MANUAL.md"
    need(
        text.strip() and text.count("```") % 2 == 0 and not private_content(text.encode()),
        1,
        "围栏与秘密",
    )
    header = text.splitlines()[0]
    if not copy:
        calls = check_examples(text)
    match = re.search(r"\bv\d+\.\d+\.\d+\b", header)
    need(match and "成员" in header and "维护者" in header, 1, "适用版本和对象")
    tag = match.group()
    if copy:
        need(tag == document.parent.name and "本地" in header, 1, "实施副本标签与本地用途")
    else:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
        lock = tomllib.loads((ROOT / "uv.lock").read_text("utf8"))
        need(
            [x["version"] for x in lock["package"] if x["name"] == vr.PACKAGE]
            == [project["version"]],
            1,
            "锁版本",
        )
    if copy:
        if tuple(map(int, tag[1:].split("."))) < (0, 1, 11):
            check_links(document, text, text)
            raise ValueError("MANUAL.md:1 旧版仅检查声明、隐私及链接，操作未核实，请按原版手册核对")
        calls = check_examples(text, "refs/tags/" + tag)
    # Local tags can include an unpublished draft. Verify the published target on main.
    versions = re.findall(
        r"(?m)^\$ExpectedCommit = '([a-f0-9]{40})'$", calls[0][0] if calls else ""
    )
    single = vr.installer_required(tag)
    if single:
        need(not calls, 1, "单文件入口无需脚本")
        versions = re.findall(r"正式提交 [`]?([a-f0-9]{40})[`]?", text)
        for term in (
            vr.installer_name(tag),
            "双击",
            "联网",
            "YES",
            "已通过",
            "Maintenance.exe",
            "按原记录回滚",
            "离线",
            "停服",
            "卸载",
            "保留",
            "新增",
            "OVERWRITE",
        ):
            need(term in text, 1, "单文件维护步骤 " + term)
        need(
            f"https://github.com/{vr.REPO}/releases/download/{tag}/{vr.installer_name(tag)}"
            in release_links(text),
            1,
            "正式安装入口",
        )
    need(len(versions) == 1, 1, "正式提交")
    sha = versions[0]
    local = subprocess.check_output(
        ["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"],
        cwd=ROOT,
        text=True,
        stderr=subprocess.PIPE,
    ).strip()
    need(local == sha, 1, "正式标签指向")
    revision = sha if copy else None
    if not copy:
        readme = (ROOT / "README.md").read_text("utf8")
        need("MANUAL.md" in release_links(readme), 1, "README 手册入口")
        check_readme(readme)
        check_links(ROOT / "README.md", readme, text)
    check_links(document, text, text)
    need(
        f"https://github.com/{vr.REPO}/releases/tag/{tag}" in release_links(text),
        1,
        "正式版下载链接",
    )
    prefix = vr.PACKAGE.replace("-", "_") + "-" + tag[1:]
    for task, terms in {
        "下载": (prefix + "-py3-none-any.whl", prefix + ".tar.gz", "匿名", "联网"),
        "安装": ("INSTALL_OK", "INSTALL_FAILED"),
        "配置": (
            "Codex CLI",
            "config.toml",
            "Claude Code",
            ".claude.json",
            "DeepSeek Harness",
            "cordis.patch.yml",
            "合并",
            "保留",
            "重启",
            "replicator://input-contract",
            *(("ZHENZHEN_IMAGE_API_KEY", "seedance") if not copy or "Seedance" in text else ()),
            "ZHENZHEN_GEMINILLM_API_KEY",
            "ZHENZHEN_GPTIMAGEGEN_API_KEY",
        ),
        "升级": ("UPGRADE_OK", "UPGRADE_FAILED", "-Overwrite", "停服", "record.json"),
        "维护": (
            "DIAGNOSE_OK",
            "ROLLBACK_OK",
            "ROLLBACK_FAILED",
            "离线",
            "新增",
            "UNINSTALL_OK",
            "卸载",
        ),
        "使用": (
            "references/",
            "products/",
            "brief/",
            "prepare_run",
            "授权",
            "收费",
            "execute_run",
            "run_id",
            "get_run",
            "artifacts/",
        ),
    }.items():
        if single and task in ("安装", "升级", "维护"):
            continue
        if single and task == "下载":
            terms = ("匿名", "联网")
        for term in terms:
            need(term in text, 1, f"{task}步骤中的 {term}")
    if not single:
        check_calls(calls, tag, sha)
        if (
            not copy
            or vr.windows_required(tag)
            or "start_windows.ps1" in text
            or "$launcher" in text
        ):
            check_windows_calls(text)
    if level != "dev":
        record = ROOT / "docs/releases" / f"{tag}.md"
        if not offline:
            published(record.read_text("utf8") if record.exists() else None, tag, sha)
        for name in (
            "install.ps1",
            "diagnose.ps1",
            "uninstall.ps1",
            "upgrade.ps1",
            "rollback.ps1",
            "verify_upgrade.py",
            "smoke.py",
            "maintenance-entry.ps1",
        ):
            need(material("scripts/" + name, revision), 1, "维护入口")
        need("Overwrite" in material("scripts/maintenance-entry.ps1", revision), 1, "强制参数")
    if offline:
        print("离线复核，尚未在线核实正式标签、提交、附件摘要、验收作业与实际入口")
    print(document.relative_to(ROOT), "6 tasks, 3 stdio formats, PowerShell", tag, level)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--level", choices=["dev", "main", "release"], default="main")
    parser.add_argument(
        "--manual", type=Path, help="根手册或 .local/manuals/<正式标签>/MANUAL.md，相对调用目录"
    )
    parser.add_argument("--offline", action="store_true", help="仅本地文档复核，不授予发布资格")
    args = parser.parse_args(argv)
    if args.offline and args.level == "release":
        parser.error("正式验收不可使用 --offline")
    raw = args.manual or ROOT / "MANUAL.md"
    path = Path(os.path.abspath(raw))
    label = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name
    try:
        need(
            path == ROOT / "MANUAL.md"
            or (
                path.parent.parent == ROOT / ".local/manuals"
                and path.name == "MANUAL.md"
                and re.fullmatch(r"v\d+\.\d+\.\d+", path.parent.name)
            ),
            1,
            "目标路径",
        )
        need(path.resolve() == path, 1, "实际目标路径")
        need(path.is_file(), 1, "文件缺失")
        validate(path.read_text("utf8"), args.level, document=path, offline=args.offline)
    except Exception as exc:
        reason = str(exc)
        if not reason.startswith(("MANUAL.md:", "README.md:")):
            reason = "MANUAL.md:1 请核对本地标签、版本材料、工具和正式证据"
        raise SystemExit(reason.replace("MANUAL.md:", f"{label}:", 1)) from None


if __name__ == "__main__":
    main()
