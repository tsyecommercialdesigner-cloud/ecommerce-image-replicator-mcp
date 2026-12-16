"""Smoke-test candidate distributions in disposable locked runtime environments."""

import argparse
import os
import runpy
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


vr = runpy.run_path(str(ROOT / "scripts/verify_release.py"))
secrets = runpy.run_path(str(ROOT / "scripts/check_secrets.py"))


def members(names):
    if len(set(names)) != len(names):
        raise ValueError("Duplicate member")
    for name in names:
        if (
            secrets["private_path"](name)
            or name.startswith("/")
            or "\\" in name
            or ":" in name
            or any(
                x.lower()
                in {
                    "..",
                    "__pycache__",
                    ".cache",
                }
                or x.endswith((".pyd", ".pyc"))
                for x in name.split("/")
            )
        ):
            raise ValueError("Unsafe archive member")


def check_templates(names, read):
    for name in names:
        if name.lower().split("/")[-1] == ".env.example" and secrets["private_content"](read(name)):
            raise ValueError("Private template content")


def call(*args, cwd=None):
    subprocess.run([str(a) for a in args], cwd=cwd or ROOT, check=True, timeout=240)


def check_archive(package: Path, expected: str) -> None:
    """Reject inconsistent or ambiguous candidate archives before installation."""
    if package.suffix == ".whl":
        with zipfile.ZipFile(package) as wheel:
            members(wheel.namelist())
            if any(i.external_attr >> 28 == 10 for i in wheel.infolist()):
                raise ValueError("Archive link")
            check_templates(wheel.namelist(), wheel.read)
            (entry,) = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
            data = wheel.read(entry)
    else:
        with tarfile.open(package) as source:
            members(source.getnames())
            if any(not (i.isfile() or i.isdir()) for i in source):
                raise ValueError("Archive link")
            check_templates(source.getnames(), lambda name: source.extractfile(name).read())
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
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--manifest", action="store_true")
    args = parser.parse_args()
    env = os.environ
    tag = "v" + tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
    if args.download:
        files = vr["frozen"](tag, env["ARTIFACT"], env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"])
        args.directory.mkdir(exist_ok=False)
        for name, data in files.items():
            (args.directory / name).write_bytes(data)
    items = vr["packages"](tag, vr["local"](args.directory))
    digest = vr["digest"](vr["canonical"](items))
    print(items, digest)
    if args.download:
        vr["require"](digest == env["DIGEST"])
        return
    if args.manifest:
        with open(env["GITHUB_OUTPUT"], "a") as f:
            print("digest=" + digest, file=f)
        return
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
            os.environ["UV_CACHE_DIR"] = str(temp / f"cache-{index}")
            env = temp / f"env-{index}"
            call("uv", "venv", env, "--python", "3.12")
            python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            call("uv", "pip", "sync", "--python", python, lock)
            call("uv", "pip", "install", "--python", python, "--no-deps", package.resolve())
            call("uv", "pip", "check", "--python", python)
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
