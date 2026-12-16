"""Shared local/CI quality gate; preserve each subprocess's failure status."""

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def remove_temporary(path: Path):
    cache = (ROOT / ".cache").resolve()
    resolved = path.resolve()
    if (
        resolved == cache
        or not resolved.is_relative_to(cache)
        or path.is_symlink()
        or path.is_junction()
    ):
        raise ValueError("Cleanup must stay inside the workspace test cache")

    def readonly_retry(function, filename, error):
        if not isinstance(error, PermissionError):
            raise error
        # Git objects are read-only on Windows; do not suppress a real ACL/lock failure.
        os.chmod(filename, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
        function(filename)

    shutil.rmtree(path, onexc=readonly_retry)


def validate_report(path):
    suites = ET.parse(path).findall(".//testsuite")
    executed = sum(int(s.get("tests")) - int(s.get("skipped", "0")) for s in suites)
    if not executed or any(int(s.get(k, "0")) for k in ["failures", "errors"] for s in suites):
        raise ValueError("Missing or failed test results")
    return executed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--level", choices=["dev", "main", "release"], default="dev")
    parser.add_argument("--scope", choices=["regular", "docs"], default="regular")
    args = parser.parse_args()
    level = args.level
    full = level == "release"
    docs = args.scope == "docs" and not full
    cache = ROOT / ".cache"
    reports = Path(os.environ.get("CHECK_REPORTS", cache / "validation"))
    reports.mkdir(parents=True, exist_ok=True)
    cache.mkdir(exist_ok=True)
    temp = Path(tempfile.mkdtemp(dir=cache, prefix="check-"))
    xml = temp / "tests.xml"
    py = sys.executable
    result = {
        "level": level,
        "scope": "docs" if docs else "regular",
        "sha": os.getenv("TARGET")
        if full and os.getenv("GITHUB_ACTIONS")
        else os.getenv("GITHUB_SHA")
        or subprocess.check_output(["git", "rev-parse", "HEAD"]).decode().strip(),
        "event": os.getenv("GITHUB_EVENT_NAME", "local"),
        "branch": os.getenv("GITHUB_REF"),
        "baseline": os.getenv("BASELINE"),
        "reason": os.getenv("SCOPE_REASON", "explicit"),
        "job": os.getenv("GITHUB_JOB"),
        "os": sys.platform,
        "url": f"https://github.com/{os.getenv('GITHUB_REPOSITORY')}/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
        if os.getenv("GITHUB_RUN_ID")
        else None,
        "run": os.getenv("GITHUB_RUN_ID"),
        "steps": [],
        "tests": 0,
    }

    def run(*cmd):
        start = time.monotonic()
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        result["steps"].append(
            dict(command=list(cmd[1:]), exit=rc, seconds=round(time.monotonic() - start, 2))
        )
        if rc:
            raise SystemExit(rc)

    try:
        if full:
            run(py, "-m", "ruff", "format", "--check", "src", "tests", "scripts")
            run(py, "-m", "ruff", "check", "src", "tests", "scripts")
            run(py, "-m", "mypy", "src")
            run(py, "scripts/ci_checks.py", "docs", "--base", "HEAD", "--all")
        run(py, "scripts/check_manual.py", "--level", level)
        if docs:
            run(py, "scripts/check_secrets.py")
            run(
                py,
                "-m",
                "pytest",
                "-q",
                "tests/test_manual.py",
                f"--basetemp={temp}/cases",
                f"--junitxml={xml}",
                "-m",
                "component" if level == "dev" else "contract",
            )
            result["tests"] = validate_report(xml)
        else:
            tests = ["-q", f"--basetemp={temp}/cases", f"--junitxml={xml}"]
            if full:
                os.environ["COVERAGE_FILE"] = str(temp / ".coverage")
                run(py, "-m", "coverage", "run", "--source=src", "-m", "pytest", *tests)
                run(py, "-m", "coverage", "xml", "-o", str(reports / "coverage.xml"))
            else:
                run(
                    py,
                    "-m",
                    "pytest",
                    *tests,
                    "-m",
                    "unit or component" if level == "dev" else "contract or integration",
                )
            result["tests"] = validate_report(xml)
        return 0
    finally:
        if xml.exists():
            shutil.copyfile(xml, reports / f"{level}.xml")
        (reports / f"{level}.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        print(json.dumps(result))
        remove_temporary(temp)


if __name__ == "__main__":
    sys.exit(main())
