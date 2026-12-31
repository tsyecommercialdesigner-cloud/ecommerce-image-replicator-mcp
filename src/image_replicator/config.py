"""Explicit project-root configuration; never search the caller's cwd for secrets."""

import os
import sys
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import Literal

from dotenv.parser import parse_stream

KEYS = ("ZHENZHEN_IMAGE_API_KEY",)


def windows_user_value(name: str) -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            return str(value)
    except FileNotFoundError:
        return None


def parse_env(content: str) -> dict[str, str | None]:
    """Parse literal settings without interpolation or silent duplicates."""
    values: dict[str, str | None] = {}
    for binding in parse_stream(StringIO(content)):
        if binding.error:
            raise ValueError("Invalid syntax in project .env")
        if binding.key is not None:
            if binding.key in values:
                raise ValueError(f"Duplicate .env field: {binding.key}")
            values[binding.key] = binding.value
    return values


def key_source(values: dict[str, str | None], name: str) -> tuple[str, str | None]:
    """Return the first defined source, including explicitly empty values."""
    if name in values:
        return ".env", values[name]
    if name in os.environ:
        return "进程环境", os.environ[name]
    value = windows_user_value(name)
    return ("Windows 用户环境" if value is not None else ""), value


def valid_key(value: str | None) -> bool:
    return bool(value and value.isascii() and value.isprintable() and value.strip())


def read_keys(project_root: Path) -> dict[str, str]:
    try:
        content = (project_root / ".env").read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        content = ""
    except (OSError, UnicodeError):
        raise ValueError("Cannot read project .env") from None
    values = parse_env(content)
    result = {}
    for name in KEYS:
        source, value = key_source(values, name)
        if not source:
            raise ValueError(f"Missing credential: {name}")
        if value is None or not valid_key(value):
            raise ValueError(f"Empty or invalid credential: {name}")
        result[name] = value
    return result


@dataclass(frozen=True)
class Settings:
    project_root: Path
    workspace: Path
    # None disables an application limit; provider limits still apply.
    max_batch_images: int | None = None
    max_request_bytes: int | None = None
    max_output_tokens: int | None = None
    download_hosts: tuple[str, ...] | None = None
    poll_seconds: float = 5.0
    poll_timeout: float | None = None
    max_download_bytes: int | None = None
    max_input_bytes: int | None = None
    max_input_pixels: int | None = None
    http_timeout: float | None = None
    base_url: str = field(default="https://api.seedance.nz", init=False)
    proxy_mode: Literal["environment", "direct"] = "environment"

    def __post_init__(self):
        self.validate_execution()

    def validate_execution(self):
        if self.proxy_mode not in {"environment", "direct"}:
            raise ValueError("proxy-mode must be environment or direct")
        for name in (
            "max_batch_images",
            "max_request_bytes",
            "max_output_tokens",
            "max_download_bytes",
            "max_input_pixels",
            "max_input_bytes",
        ):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value <= 0):
                raise ValueError(f"{name.replace('_', '-')} must be a positive integer if set")
        for name in ("poll_timeout", "http_timeout"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, (int, float)) or value <= 0):
                raise ValueError(f"{name.replace('_', '-')} must be positive if set")

    def request_exceeds_limit(self, size: int) -> bool:
        return self.max_request_bytes is not None and size > self.max_request_bytes
