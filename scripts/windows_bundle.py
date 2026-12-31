"""Fetch pinned upstream archives separately from offline assembly."""

import argparse
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

import verify_release as vr

# fmt: off
SOURCES = {
    "PowerShell/PowerShell/releases/download/v7.7.1/PowerShell-7.7.1-win-x64.zip": "8f4c3878c8da9a5a599c23294fd585ab3c4269a4ec140cf18b7904cdca132a48",  # noqa: E501
    "git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip": "e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28",  # noqa: E501
    "astral-sh/uv/releases/download/0.12.23/uv-x86_64-pc-windows-msvc.zip": "75d05de6762778c31ee183398de7dd15093fad0ed90b1f236d8205ea5ec00c90",  # noqa: E501
    "astral-sh/python-build-standalone/releases/download/20260901/cpython-3.12.14%2B20260901-x86_64-pc-windows-msvc-install_only.tar.gz": "e90c1b6419da3bd812dd73bb3de40287a21abf153438147639ec5e20375ea93f",  # noqa: E501
    "https://raw.githubusercontent.com/astral-sh/uv/0.12.23/LICENSE-MIT": "860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c",  # noqa: E501
    "https://raw.githubusercontent.com/astral-sh/uv/0.12.23/LICENSE-APACHE":"c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",  # noqa: E501
}
# fmt: on


def materials(folder: Path, fetch: bool = False):
    folder.mkdir(parents=True, exist_ok=True)
    for url, expected in SOURCES.items():
        path = folder / url.split("/")[-1]
        if not path.exists() and fetch:
            subprocess.run(
                [
                    "curl.exe",
                    "-q",
                    "-fLsS",
                    "--retry",
                    "2",
                    "--max-time",
                    "180",
                    "-o",
                    str(path),
                    url if url.startswith("https:") else "https://github.com/" + url,
                ],
                check=True,
            )
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"incorrect archive: {path.name}")
        print(path.name, flush=True)
        yield path


TOOLS = (
    "install.ps1",
    "diagnose.ps1",
    "upgrade.ps1",
    "uninstall.ps1",
    "rollback.ps1",
    "maintenance-entry.ps1",
    "maintenance.py",
    "verify_release.py",
    "runtime_probe.py",
    "smoke.py",
    "verify_upgrade.py",
    "check_secrets.py",
)


def assemble(root, dist, cache, fetch=False):
    tag = "v" + tomllib.loads((root / "pyproject.toml").read_text("utf8"))["project"]["version"]
    vr.require(vr.windows_required(tag))
    wheel = dist / (vr.PACKAGE.replace("-", "_") + "-" + tag[1:] + "-py3-none-any.whl")
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        base = Path(tmp)
        private = base / "private"
        for path, dest in zip(
            materials(cache, fetch), ("pwsh", "git", "uv", "python", "uv", "uv"), strict=True
        ):
            if path.suffix == ".zip":
                with zipfile.ZipFile(path) as z:
                    z.extractall(private / dest)
            elif path.suffix == ".gz":
                with tarfile.open(path) as z:
                    z.extractall(private, filter="data")
            else:
                shutil.copyfile(path, private / dest / path.name)
        for name in (
            "pwsh/LICENSE.txt",
            "pwsh/ThirdPartyNotices.txt",
            "python/LICENSE.txt",
            "git/LICENSE.txt",
            "pwsh/pwsh.exe",
            "git/cmd/git.exe",
            "uv/uv.exe",
            "python/python.exe",
        ):
            vr.require((private / name).is_file())
        if vr.signed_record_required(tag):
            modulus = os.environ.get("EIR_RELEASE_MODULUS", "")
            vr.signing_modulus(modulus)
            (base / "release-key.txt").write_text(modulus, encoding="ascii")
        (base / "scripts").mkdir()
        for name in TOOLS:
            shutil.copyfile(root / "scripts" / name, base / "scripts" / name)
        for src in (root / "pyproject.toml", root / "uv.lock", wheel):
            shutil.copyfile(src, base / src.name)
        subprocess.run(
            [
                private / "uv/uv.exe",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--no-header",
                "--offline",
                "--output-file",
                base / "runtime.txt",
            ],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        with zipfile.ZipFile(
            dist / vr.windows_name(tag), "x", zipfile.ZIP_DEFLATED, compresslevel=2
        ) as z:
            for p in base.rglob("*"):
                if p.is_file() and p.suffix != ".pyc":
                    z.write(p, p.relative_to(base))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    cache = Path(".cache/windows-tools").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    assemble(Path.cwd(), Path("dist").resolve(), cache, args.fetch)
