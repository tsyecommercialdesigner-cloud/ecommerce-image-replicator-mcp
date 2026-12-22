"""Run with the actual installation interpreter before stdio discovery."""

import importlib.metadata
import importlib.util
import subprocess
import sys
from pathlib import Path


def verify(project, commit, version):
    packaged = commit == "wheel"
    sha = (
        commit
        if packaged
        else (
            subprocess.check_output(["git", "-C", project, "rev-parse", "HEAD"], timeout=30)
            .decode()
            .strip()
        )
    )
    if (
        sha != commit
        or Path(sys.prefix) != project / ".venv"
        or Path(sys.executable) != project / ".venv/Scripts/python.exe"
    ):
        raise ValueError("Interpreter or commit mismatch")
    dist = importlib.metadata.distribution("ecommerce-image-replicator-mcp")
    entries = [e.value for e in dist.entry_points if e.name == "ecommerce-image-replicator"]
    if dist.version != version or entries != ["image_replicator.server:main"]:
        raise ValueError("Installed entry point mismatch")
    base = project / (".venv/Lib/site-packages" if packaged else "src")
    if packaged:
        for native in ("PIL._imaging", "pydantic_core._pydantic_core"):
            path = Path(importlib.util.find_spec(native).origin).resolve()
            if not path.is_relative_to(base) or path.suffix != ".pyd":
                raise ValueError("Native module origin mismatch")
    for module in ("__init__", "__main__", "server"):
        name = "image_replicator" + ("." + module if module != "__init__" else "")
        if Path(importlib.util.find_spec(name).origin).resolve() != base / "image_replicator" / (
            module + ".py"
        ):
            raise ValueError("Module origin mismatch")
    print(version)


if __name__ == "__main__":
    verify(Path(sys.argv[1]), *sys.argv[2:])
