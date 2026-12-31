"""Local console setup for the installed instance. Never contact the provider."""

import os
import re
import sys
import tempfile
import warnings
from getpass import GetPassWarning, getpass
from io import StringIO
from pathlib import Path

from dotenv.parser import parse_stream

from .config import KEYS, key_source, parse_env, read_keys, valid_key

NAME = KEYS[0]


def _read(path: Path) -> bytes | None:
    if path.is_symlink() or path.is_junction():
        raise ValueError
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _update(text: str, value: str) -> str:
    """Change just the parsed binding, preserving unrelated lines and comments."""
    assignment = NAME + "='" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    start = 0
    for binding in parse_stream(StringIO(text)):
        original = binding.original.string
        if binding.key != NAME:
            start += len(original)
            continue
        prefix = original[: len(original) - len(original.lstrip())]
        # Restrict replacements to one line. Never edit part of a multiline value.
        line = original.lstrip().rstrip("\r\n")
        if "\r" in line or "\n" in line:
            raise ValueError
        comment = ""
        for match in re.finditer("#", line):
            pos = match.start()
            try:
                if parse_env(line[:pos]).get(NAME) == binding.value:
                    comment = " " + line[pos:]
                    break
            except ValueError:
                continue  # A hash inside a quoted value.
        ending = original[len(original.rstrip("\r\n")) :]
        return text[:start] + prefix + assignment + comment + ending + text[start + len(original) :]
    newline = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith(("\n", "\r")):
        text += newline
    return text + assignment + newline


def _save(path: Path, before: bytes | None, value: str) -> None:
    if not valid_key(value):
        raise ValueError
    raw = before or b""
    text = raw.decode("utf-8-sig")
    updated = _update(text, value)
    if parse_env(updated) != {**parse_env(text), NAME: value}:
        raise ValueError
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf8"
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / ".env"
        staged.write_bytes(updated.encode(encoding))
        if read_keys(staged.parent)[NAME] != value or _read(path) != before:
            raise ValueError
        if before is not None and os.name == "nt":
            # Keep the existing file's Windows DACL when replacing its contents.
            import ctypes

            if not ctypes.windll.kernel32.ReplaceFileW(str(path), str(staged), None, 0, None, None):
                raise OSError
        else:
            staged.replace(path)


def configure(project: Path, *, first: bool) -> int:
    """Return 0 on success, 1 on failure, 2 on cancel, 3 if the write is unconfirmed."""
    saving = False
    saved = False
    try:
        path = project / ".env"
        before = _read(path)
        source, current = key_source(parse_env((before or b"").decode("utf-8-sig")), NAME)
        if valid_key(current):
            print(f"API Key 已配置，来源为{source}。未验证远端认证。")
            if source == "进程环境":
                print("请确认 MCP 客户端也能读取该环境变量。")
            if first:
                return 0
        elif source:
            print(f"{source} 中的 API Key 为空或无效。")
        else:
            print("尚未配置 API Key。请向团队负责人获取。")
        print(f"仅保存到 {path}，本地明文配置优先于环境变量。")
        if not sys.stdin.isatty() or sys.stdin is not sys.__stdin__:
            return 2
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            value = getpass("粘贴新 API Key（输入隐藏，直接回车跳过）> ").strip(" ")
        if not value:
            return 2
        if not valid_key(value):
            print("API Key 只能包含可打印的 ASCII 字符，请检查粘贴内容。未写入配置。")
            return 1
        if input("输入 YES 确认保存或更换，其他输入取消 > ") != "YES":
            return 2
        saving = True
        _save(path, before, value)
        saved = True
        if read_keys(project)[NAME] != value:
            raise ValueError
        print("API Key 已保存并通过本地读取检查。请重启对应 MCP。未验证远端认证。")
        return 0
    except (KeyboardInterrupt, EOFError):
        if not saving:
            return 2
    except (OSError, ValueError, GetPassWarning):
        if not saved:
            print("无法确认密钥配置。请核对 .env 格式、重复字段和写入权限，勿发送密钥。")
            return 1
    print("配置可能已写入，但未完成本地复核。请在 Maintenance.exe 中重新核对，勿发送密钥。")
    return 3


if __name__ == "__main__":
    sys.exit(configure(Path(sys.prefix).parent, first=sys.argv[1:] == ["install"]))
