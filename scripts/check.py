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
    if executed <= 0 or any(int(s.get(k, "0")) for k in ["failures", "errors"] for s in suites):
        raise ValueError("Missing or failed test results")
    return executed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--level", choices=["dev", "main", "release", "e2e"], default="dev")
    parser.add_argument("--scope", choices=["regular", "docs"], default="regular")
    args = parser.parse_args()
    level = args.level
    full = level == "release"
    e2e = level == "e2e"
    docs = args.scope == "docs" and not full
    cache = ROOT / ".cache"
    reports = Path(os.environ.get("CHECK_REPORTS", cache / "validation"))
    reports.mkdir(parents=True, exist_ok=True)
    cache.mkdir(exist_ok=True)
    temp = Path(tempfile.mkdtemp(dir=cache, prefix="check-"))
    py = sys.executable
    result = {
        "level": level,
        "scope": "docs" if docs else "regular",
        "sha": os.getenv("TARGET")
        if (full or e2e) and os.getenv("GITHUB_ACTIONS")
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
        "attempt": os.getenv("GITHUB_RUN_ATTEMPT"),
        "run": os.getenv("GITHUB_RUN_ID"),
        "categories": {},
        "steps": [],
        "tests": 0,
    }

    def run(*cmd):
        start = time.monotonic()
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        result["steps"].append(
            dict(
                command=[s.replace(str(temp), "<temp>") for s in cmd[1:]],
                exit=rc,
                seconds=round(time.monotonic() - start, 2),
            )
        )
        if rc:
            raise SystemExit(rc)

    try:
        if full:
            run(py, "-m", "ruff", "format", "--check", "src", "tests", "scripts")
            run(py, "-m", "ruff", "check", "src", "tests", "scripts")
            run(py, "-m", "mypy", "src")
            run(py, "scripts/ci_checks.py", "docs", "--base", "HEAD", "--all")
        if not e2e:
            run(py, "scripts/check_manual.py", "--level", level)
        if docs:
            run(py, "scripts/check_secrets.py")
        groups = ("unit", "component") if level == "dev" else ("contract", "integration")
        for group in (level,) if full or e2e else groups:
            xml = temp / f"{group}.xml"
            tests = ["-q", f"--basetemp={temp}/{group}", f"--junitxml={xml}"]
            status = result["categories"][group] = {"tests": 0, "exit": 1}
            if full:
                os.environ["COVERAGE_FILE"] = str(temp / ".coverage")
                run(py, "-m", "coverage", "run", "--source=src", "-m", "pytest", *tests)
                run(py, "-m", "coverage", "xml", "-o", str(reports / "coverage.xml"))
            elif e2e:
                run(
                    py,
                    "-m",
                    "pytest",
                    *tests,
                    "tests/test_mcp.py::test_official_mcp_client_stdio_contracts",
                    "tests/test_workflow.py::test_full_graph_and_sqlite_resume",
                )
            else:
                if docs:
                    tests.append("tests/test_manual.py")
                run(py, "-m", "pytest", *tests, "-m", group)
            count = validate_report(xml)
            skipped = [s.get("message", "").strip() for s in ET.parse(xml).iter("skipped")]
            if not all(skipped):
                raise ValueError("Missing skip reason")
            status.update(tests=count, exit=0, skipped=skipped)
            result["tests"] += count
        return 0
    finally:
        for xml in temp.glob("*.xml"):
            shutil.copyfile(xml, reports / f"{level}-{xml.name}")
        (reports / f"{level}.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        print(json.dumps(result))
        if summary := os.getenv("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf8") as stream:
                print(f"### {level} / {result['scope']} / {sys.platform}", file=stream)
                for step in result["steps"]:
                    command = " ".join(step["command"])
                    print(
                        f"- `{command}` ({step['seconds']}s, exit {step['exit']})",
                        file=stream,
                    )
                for name, item in result["categories"].items():
                    print(f"- {name}: {item['tests']} passed, exit {item['exit']}", file=stream)
                    for reason in item.get("skipped", []):
                        print(f"  - skipped: {reason}", file=stream)
        remove_temporary(temp)


if __name__ == "__main__":
    sys.exit(main())
