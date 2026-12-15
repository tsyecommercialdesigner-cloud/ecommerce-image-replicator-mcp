"""Smoke-test candidate distributions in disposable locked runtime environments."""

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def call(*args, cwd=None):
    subprocess.run([str(a) for a in args], cwd=cwd or ROOT, check=True, timeout=240)


def check_archive(package: Path, expected: str) -> None:
    """Reject inconsistent or ambiguous candidate archives before installation."""
    if package.suffix == ".whl":
        with zipfile.ZipFile(package) as wheel:
            (entry,) = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
            data = wheel.read(entry)
    else:
        with tarfile.open(package) as source:
            (item,) = [p for p in source if p.name.endswith("/PKG-INFO") and p.name.count("/") == 1]
            if not item.isfile():
                raise ValueError("Invalid package metadata")
            data = source.extractfile(item).read()
    meta = BytesParser().parsebytes(data)
    if meta.get_all("Version") != [expected] or meta.get_all("Name") != [
        "ecommerce-image-replicator-mcp"
    ]:
        raise ValueError("Candidate identity mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="candidate-install-", dir=cache))
    try:
        (wheel,) = args.directory.glob("*.whl")
        (source,) = args.directory.glob("*.tar.gz")
        expected = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
        for package in (wheel, source):
            check_archive(package, expected)
        lock = temp / "runtime.txt"
        with lock.open("w", encoding="utf-8") as handle:
            subprocess.run(
                ["uv", "export", "--locked", "--no-dev", "--no-emit-project"],
                cwd=ROOT,
                stdout=handle,
                check=True,
                timeout=120,
            )
        for index, package in enumerate((wheel, source)):
            env = temp / f"env-{index}"
            call("uv", "venv", env, "--python", "3.12")
            python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            call("uv", "pip", "sync", "--python", python, lock)
            call("uv", "pip", "install", "--python", python, "--no-deps", package.resolve())
            call(
                python,
                ROOT / "scripts/smoke.py",
                "--project-root",
                temp,
                "--expected-version",
                expected,
                cwd=temp,
            )
    finally:
        shutil.rmtree(temp)


if __name__ == "__main__":
    main()
