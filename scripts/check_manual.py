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

import verify_release as vr
import yaml
from check_secrets import PATTERNS
from ci_policy import SHELLS, bash_path, code_blocks
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PARSERS = {"toml": tomllib.loads, "json": json.loads, "yaml": yaml.safe_load}
SERVICE = "ecommerce-image-replicator"
INSTALL = "D:/MCP/" + vr.PACKAGE
PENDING = "<待确认完整SHA>"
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
    diff = git("diff", "--no-renames", "--name-only", sha, head, "--").splitlines()
    need(diff == ["MANUAL.md"], 1, "回填范围或单独核实混改")

    def instructions(ref):
        manual = git("show", ref + ":MANUAL.md").replace(PENDING, sha)
        before, marker, rest = manual.partition(f"\n## {tag} 发行记录\n")
        need(marker and "\n## " in rest, 1, "回填发行段落")
        # Keep the release notice and current evidence editable, not the operating steps.
        before = re.sub(rf"(?m)^> .*?{re.escape(tag)}.*$", "> RELEASE", before, count=1)
        return before, rest.split("\n## ", 1)[1]

    need(instructions(sha) == instructions(head), 1, "回填夹带操作说明")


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

    # Scope applies to the backfill itself. Later changes must not invalidate it.
    revision = git("log", "-1", "--format=%H", "--", "MANUAL.md")
    provenance(tag, sha, revision, git)
    baseline = os.getenv("BASELINE")
    if baseline and git("rev-parse", "HEAD:MANUAL.md") != git("rev-parse", baseline + ":MANUAL.md"):
        paths = git("diff", "--no-renames", "--name-only", baseline, "HEAD", "--")
        need(paths == "MANUAL.md", 1, "当前 PR 混入其他回填内容")
    info, date = vr.official(tag, sha)
    need(datetime.datetime.fromisoformat(date).tzinfo and date in section, 1, "发布时间及时区")
    links = set(release_links(section))
    need("https://github.com/" + vr.REPO + "/releases/tag/" + tag in links, 1, "Release 链接")
    need(info["target"] == sha, 1, "发行目标")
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


def validate(text, level):
    main = level != "dev"
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
    tag = "v" + project["version"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf8"))
    need(
        [x["version"] for x in lock["package"] if x["name"] == vr.PACKAGE] == [tag[1:]], 1, "锁版本"
    )
    readme = (ROOT / "README.md").read_text("utf8")
    need(tag in readme, 1, "README 版本")
    check_readme(readme)
    titles = [
        "环境准备",
        "项目初始化",
        "可用性测试",
        "客户端配置",
        "启动排障",
        "文件清单",
        "资源清单",
        "功能说明",
        "注意事项",
        "常见问题",
    ]
    parts = re.split(r"(?m)^## (\d+)\. ", text)
    need(len(parts) == 21, 1, "十节结构")
    for i, title in enumerate(titles, 1):
        part = parts[2 * i]
        need(
            parts[2 * i - 1] == str(i)
            and part.startswith(title)
            and part.partition("\n")[2].strip(),
            1,
            title,
        )
    need(text.count("```") % 2 == 0 and not any(p.search(text) for p in PATTERNS), 1, "围栏与秘密")
    hosts = ROOT / "docs/hosts"
    templates = [
        "cherry-studio.json",
        "codex.toml",
        "claude-code.json",
        "claude-3p.json",
        "dsh.cordis.patch.yml",
    ]
    ref = json.loads((ROOT / ".mcp.json.example").read_text("utf8"))
    service = ref["mcpServers"][SERVICE]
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
    examples = []
    for lang, body, line in code_blocks(text):
        if lang in ("", "text"):
            continue
        if lang in SHELLS:
            parse_shell(lang, body, line)
            examples.append((lang, body, line))
            continue
        try:
            parse = CONFIG_PARSERS[lang]
            data = parse(body)
            if not templates:
                continue
            template = templates.pop(0)
            need(data == parse((hosts / template).read_text("utf8")), line, "Host 模板")
            if lang == "toml":
                need(data["mcp_servers"][SERVICE] == service, line, "Codex 参数")
            elif lang == "json":
                need(data == ref, line, "Claude 或 Cherry 参数")
            else:
                config = data[0]["insert"][0]["config"]
                need(
                    config["serverName"] == SERVICE
                    and config["transport"] == "stdio"
                    and all(config[k] == v for k, v in service.items())
                    and all("[::1]" not in config["env"][k] for k in ("NO_PROXY", "no_proxy")),
                    line,
                    "DSH 旁路",
                )
        except Exception:
            raise ValueError(f"MANUAL.md:{line} 请修正 {lang} 示例或模板") from None
    need(
        not templates
        and all(
            x in parts[8]
            for x in ("Claude-3p", "Claude Code", "Codex", "web", "desktop", "multica")
        ),
        1,
        "Host 和 profile",
    )
    for lang in ("powershell", "bash", "zsh"):
        for cli in ("codex", "claude", "dsh"):
            commands = [
                b
                for language, b, _ in examples
                if language == lang and re.search(r"(?m)^\s*" + cli + r"(?:\.exe)? ", b)
            ]
            need(len(commands) == 1, 1, cli + " " + lang + " 组合")
            cmd = commands[0].replace("\\", "/").replace("'", "")
            if cli == "dsh":
                need(
                    cmd.count("--profile web --patch") == 2 and "--dump-config" in cmd,
                    1,
                    "DSH overlay",
                )
            else:
                need(
                    "mcp get " + SERVICE in cmd
                    and SERVICE + " -- uv " + " ".join(expected) in cmd
                    and (
                        "--transport stdio --scope user" in cmd
                        if cli == "claude"
                        else "mcp add" in cmd
                    ),
                    1,
                    cli + " 参数",
                )
    section = parts[0].split("## " + tag + " 发行记录")[-1].split("\n## ")[0]
    (sha,) = re.findall(r"(?m)^\$ExpectedCommit = '([^']+)'", parts[4])
    need(
        "git clone --branch " + tag + " --single-branch https://github.com/" + vr.REPO in parts[4]
        and f"replicator-{tag}" in parts[4]
        and "rev-parse HEAD" in parts[4],
        1,
        "固定安装命令",
    )
    header = parts[0].split("\n## ")[0]
    if sha == PENDING:
        need(
            f"候选版 {tag}，待发布" in header
            and section.strip().startswith(f"待确认。目标标签 {tag}、")
            and PENDING in section
            and "暂不可执行" in section
            and not re.search(
                r"已经?(?:正式)?发布(?!版本)|发布成功|验收通过|已上线", header + section
            ),
            1,
            "本次候选声明与发行记录",
        )
    else:
        need(
            PENDING not in text and "待发布" not in header and "待确认" not in section,
            1,
            "清除候选占位",
        )
        vr.identity(tag, sha)
        published(section, tag, sha)

    # Accept only the six documented command forms after shell syntax validation.
    calls = [
        (body.strip().replace("\\", "/"), line + 1)
        for lang, body, line in examples
        if lang == "powershell" and ".ps1'" in body
    ]
    need(len(calls) == 6, 1, "五个入口的六条独立调用")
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
            action("diagnose"),
            upgrade,
            upgrade + " -Overwrite",
            rollback,
            action("uninstall"),
        ),
        ("首装", "诊断", "安全升级", "强制升级", "回滚", "卸载"),
        strict=True,
    ):
        need(re.fullmatch(form, cmd), line, title + "脚本、必填参数及允许的开关")
    need(calls[3][0] == calls[2][0] + " -Overwrite", calls[3][1], "两种升级的目录参数")
    need(
        all(
            name in parts[10]
            for name in (
                "UPGRADE_FAILED",
                "UPGRADE_OK",
                "ROLLBACK_FAILED",
                "ROLLBACK_OK",
                "record.json",
                "detached HEAD",
            )
        ),
        1,
        "停止与恢复",
    )
    if main:
        for target in re.findall(r"\]\(([^\s)]+)\)", text + (ROOT / "README.md").read_text("utf8")):
            if not target.startswith(("https://", "http://", "#")):
                need((ROOT / target.split("#")[0]).exists(), 1, "本地链接")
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
    print("MANUAL.md: 10 sections, 5 Host templates, 9 CLI blocks, 6 maintenance calls", tag, level)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--level", choices=["dev", "main", "release"], default="main")
    try:
        validate((ROOT / "MANUAL.md").read_text("utf8"), parser.parse_args().level)
    except Exception as exc:
        raise SystemExit(
            str(exc)
            if str(exc).startswith(("MANUAL.md:", "README.md:"))
            else "MANUAL.md:1 请核对版本、工具、正式证据和必需章节"
        ) from None
