"""Focused secret check of versionable files; reports locations, never matched values.

This checks private key blocks, common access-token forms, and nonempty API-key
assignments. It is not a replacement for a platform secret scanner/history scan.
"""

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp_|github_pat_)[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{32,}\b"),
    re.compile(r"^ZHENZHEN_(?:GEMINILLM|GPTIMAGEGEN)_API_KEY[ \t]*=[ \t]*\S+", re.M),
]


def private_path(name: str) -> bool:
    """Recognize local configuration and business files in Git and package paths."""
    return any(
        part
        in {
            ".env",
            ".replicator",
            ".venv",
            ".git",
            "secrets",
            "credentials",
            "products",
            "references",
            "brief",
            "prompts",
        }
        or (part.startswith(".env.") and part != ".env.example")
        or part.endswith((".local.json", ".sqlite", ".pem", ".key", ".pfx"))
        for part in name.lower().split("/")
    )


def private_content(content: bytes) -> bool:
    """Check ordinary assignments and JSON object keys without reporting their values."""
    text = content.decode("utf-8-sig", "replace")
    if any(pattern.search(text) for pattern in PATTERNS):
        return True
    key = r"(?:api[_-]?key|token|password|secret)"
    if text.lstrip().startswith(("{", "[")):
        found = False

        def inspect(fields):
            nonlocal found
            found |= any(re.search(key + "$", name, re.I) and value for name, value in fields)

        try:
            json.loads(text, object_pairs_hook=inspect)
            return found
        except json.JSONDecodeError:
            pass
    # Empty assignments must not consume the next line's key as their value.
    assignment = rf"""(?im)^[ \t]*['"]?[\w-]*{key}['"]?[ \t]*[:=][ \t]*['"]?[^\s'"#]+"""
    return bool(re.search(assignment, text))


def main():
    paths = (
        subprocess.check_output(["git", "ls-files", "--cached", "-z"], cwd=ROOT)
        .decode()
        .split("\0")
    )
    paths += (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                "scripts",
                "tests",
                "src",
                "docs",
                "openspec",
                ".github",
            ],
            cwd=ROOT,
        )
        .decode()
        .split(chr(0))
    )
    failures = []
    for name in sorted(set(paths) - {""}):
        path = ROOT / name
        if not path.is_file():
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for pattern in PATTERNS:
            for match in pattern.finditer(content):
                failures.append(f"{name}:{content[: match.start()].count(chr(10)) + 1}")
    if failures:
        raise SystemExit("Potential secrets at: " + ", ".join(failures))
    print("Focused secret checks passed")


if __name__ == "__main__":
    main()
