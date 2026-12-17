import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def maintenance_tools(tmp_path):
    """A clean local copy of the real maintenance entry points, without release access."""
    root = Path(__file__).resolve().parents[1]
    tool = tmp_path / "tool copy"
    (tool / "scripts").mkdir(parents=True)
    for name in [
        "pyproject.toml",
        "uv.lock",
        "scripts/upgrade.ps1",
        "scripts/install.ps1",
        "scripts/diagnose.ps1",
        "scripts/uninstall.ps1",
        "scripts/rollback.ps1",
        "scripts/maintenance-entry.ps1",
        "scripts/maintenance.py",
        "scripts/runtime_probe.py",
        "scripts/verify_release.py",
        "scripts/check_secrets.py",
        "scripts/verify_upgrade.py",
        "scripts/smoke.py",
    ]:
        shutil.copyfile(root / name, tool / name)

    def git(*args):
        subprocess.run(["git", *args], cwd=tool, check=True, capture_output=True)

    git("init", "-q")
    git("config", "core.autocrlf", "false")
    git(
        "remote",
        "add",
        "origin",
        "https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp",
    )
    git("add", ".")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=a@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    return tool


@pytest.fixture
def workspace(tmp_path):
    for directory in ["references/images_1", "products", "brief", "prompts"]:
        (tmp_path / directory).mkdir(parents=True)
    for name in ["10.png", "2.png", "1.png"]:
        Image.new("RGB", (1024, 1024), "blue").save(tmp_path / "references/images_1" / name)
    Image.new("RGB", (128, 128), "red").save(tmp_path / "products/product.jpg")
    (tmp_path / "brief/product.md").write_text("红色陶瓷杯，容量 300mL。", encoding="utf-8")
    return tmp_path


GROUPS = {
    "unit": "routing postprocessing",
    "component": "network provider optional_limits windows_paths ci_policy",
    "contract": "contracts consumer_guide operational_limits",
    "integration": "mcp adaptation workflow runtime",
    "regression": "atomic_windows background_execution analysis_recovery maintenance",
}


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        explicit = [m.name for m in item.iter_markers() if m.name in GROUPS]
        if not explicit:
            explicit = [
                k for k, v in GROUPS.items() if item.path.stem.removeprefix("test_") in v.split()
            ]
            if len(explicit) == 1:
                item.add_marker(explicit[0])
        if len(explicit) != 1:
            raise pytest.UsageError(f"Expected one test group: {item.nodeid} ({explicit})")
