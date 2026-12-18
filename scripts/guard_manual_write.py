"""Optional reminder only. No settings, file contents or user paths are logged."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def targets(event):
    data = event.get("tool_input", event)
    if not isinstance(data, dict):
        return False
    action = str(event.get("tool_name", event.get("action", "write"))).lower()
    if not any(x in action for x in ("write", "edit", "patch", "create", "overwrite", "replace")):
        return False
    names = [data.get(k) for k in ("file_path", "path", "target_file")]
    names.extend(
        re.findall(
            r"^\*\*\* (?:Update File|Delete File|Add File|Move to): (.+)$",
            str(data.get("patch", data.get("input", ""))),
            re.M,
        )
    )
    cwd = Path(event.get("cwd") or ROOT)
    return any(
        (cwd / n.strip()).resolve() == ROOT / "MANUAL.md" for n in names if isinstance(n, str)
    )


if __name__ == "__main__":
    if targets(json.load(sys.stdin)):
        print(
            "请先完整阅读 openspec/specs/manual-writing/spec.md 和 "
            "openspec/specs/manual-writing/guide.md，按下载、安装、配置、升级、维护、使用"
            "核对适用步骤和正式版入口，写后运行手册校验。"
        )
