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
    for item in info["packages"]:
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


def check_examples(text):
    templates = {"toml": "codex.toml", "json": "claude-code.json", "yaml": "dsh.cordis.patch.yml"}
    service = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))["mcpServers"][SERVICE]
    expected = [
        "--directory",
        INSTALL,
        "run",
        "--no-sync",
        "python",
        "-m",
        "image_replicator",
        "--project-root",
        INSTALL,
    ]
    need(
        service["command"] == "uv" and [x.replace("\\", "/") for x in service["args"]] == expected,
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
            template = ROOT / "docs/hosts" / templates.pop(lang)
            need(data == parse(template.read_text("utf8")), line, "模板")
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


def check_links(text, readme):
    for doc, source in (("MANUAL.md", text), ("README.md", readme)):
        for link in release_links(source):
            if link.startswith(("https://", "http://")):
                continue
            name, _, anchor = unquote(link).partition("#")
            path = ROOT / (name or doc)
            if not path.exists():
                raise ValueError(f"{doc}:1 请核对本地链接")
            if path.name == "MANUAL.md" and anchor:
                need(f"## {anchor}" in text.splitlines(), 1, "手册锚点")


def validate(text, level):
    # All six operations apply here. Check their contents, not a fixed heading count.
    need(text.count("```") % 2 == 0 and not private_content(text.encode()), 1, "围栏与秘密")
    calls = check_examples(text)
    header = text.splitlines()[0]
    match = re.search(r"\bv\d+\.\d+\.\d+\b", header)
    need(match and "成员" in header and "维护者" in header, 1, "适用版本和对象")
    tag = match.group()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf8"))
    need(
        [x["version"] for x in lock["package"] if x["name"] == vr.PACKAGE] == [project["version"]],
        1,
        "锁版本",
    )
    # Local tags can include an unpublished draft. Verify the published target on main.
    versions = re.findall(r"(?m)^\$ExpectedCommit = '([a-f0-9]{40})'$", text)
    need(len(versions) == 1, 1, "正式提交")
    sha = versions[0]
    local = subprocess.check_output(
        ["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"], cwd=ROOT, text=True
    ).strip()
    need(local == sha, 1, "正式标签指向")
    readme = (ROOT / "README.md").read_text("utf8")
    need("MANUAL.md" in release_links(readme), 1, "README 手册入口")
    check_readme(readme)
    check_links(text, readme)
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
        for term in terms:
            need(term in text, 1, f"{task}步骤中的 {term}")
    check_calls(calls, tag, sha)
    if level != "dev":
        record = ROOT / "docs/releases" / f"{tag}.md"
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
            need((ROOT / "scripts" / name).is_file(), 1, "维护入口")
        need(
            "Overwrite" in (ROOT / "scripts/maintenance-entry.ps1").read_text("utf8"), 1, "强制参数"
        )
    print("MANUAL.md: 6 tasks, 3 stdio formats, PowerShell", tag, level)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--level", choices=["dev", "main", "release"], default="main")
    try:
        validate((ROOT / "MANUAL.md").read_text("utf8"), parser.parse_args().level)
    except Exception as exc:
        raise SystemExit(
            str(exc)
            if str(exc).startswith(("MANUAL.md:", "README.md:"))
            else "MANUAL.md:1 请核对版本、工具、正式证据和适用步骤"
        ) from None
