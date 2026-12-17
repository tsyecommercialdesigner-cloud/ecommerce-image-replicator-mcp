"""Offline scheduling, artifact tampering and release replay regressions."""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_policy", ROOT / "scripts/ci_policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["src/image_replicator/network.py"], "tests/test_network.py"),
        (["src/image_replicator/workflow_v2.py"], "tests"),
        (["tests/conftest.py"], "tests"),
    ],
)
def test_related_tests_conservative(paths, expected):
    checks_spec = importlib.util.spec_from_file_location("ci_checks", ROOT / "scripts/ci_checks.py")
    checks = importlib.util.module_from_spec(checks_spec)
    checks_spec.loader.exec_module(checks)
    assert expected in checks.related(paths)


@pytest.mark.parametrize("content", ["[broken](absent.md)", "```json\n{bad}\n```", "```json\n{}"])
def test_document_failures(tmp_path, monkeypatch, content):
    checks_spec = importlib.util.spec_from_file_location("ci_checks", ROOT / "scripts/ci_checks.py")
    checks = importlib.util.module_from_spec(checks_spec)
    checks_spec.loader.exec_module(checks)
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    monkeypatch.setattr(checks, "command", lambda *a: None)
    (tmp_path / "example.md").write_text(content)
    with pytest.raises(ValueError):
        checks.documents(["example.md"])


def test_local_ignored_file_cannot_hide_a_clean_checkout_link_failure(tmp_path, monkeypatch):
    checks_spec = importlib.util.spec_from_file_location("ci_checks", ROOT / "scripts/ci_checks.py")
    checks = importlib.util.module_from_spec(checks_spec)
    checks_spec.loader.exec_module(checks)
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    monkeypatch.setattr(checks, "command", lambda *a: None)
    (tmp_path / "example.md").write_text("[private](private.md)")
    (tmp_path / "private.md").write_text("Local business data")
    with pytest.raises(ValueError, match="unversioned"):
        checks.documents(["example.md"], {"example.md"})
    checks.documents(["example.md"], {"example.md", "private.md"})


def test_windows_readonly_test_cleanup_and_scope_guard(tmp_path, monkeypatch):
    import stat

    check_spec = importlib.util.spec_from_file_location("quality_check", ROOT / "scripts/check.py")
    check = importlib.util.module_from_spec(check_spec)
    check_spec.loader.exec_module(check)
    monkeypatch.setattr(check, "ROOT", tmp_path)
    directory = tmp_path / ".cache/check-tests"
    directory.mkdir(parents=True)
    obj = directory / "git-object"
    obj.write_bytes(b"fixture")
    obj.chmod(stat.S_IREAD)
    check.remove_temporary(directory)
    assert not directory.exists()
    outside = tmp_path / "business"
    outside.mkdir()
    with pytest.raises(ValueError):
        check.remove_temporary(outside)
    with pytest.raises(ValueError):
        check.remove_temporary(tmp_path / ".cache")
    assert outside.exists()


@pytest.mark.parametrize(
    "marks,ok",
    [
        ("", False),
        ("@pytest.mark.unit", True),
        ("@pytest.mark.component\n@pytest.mark.integration", False),
        ("import nonexistent_check_123", False),
    ],
)
def test_collection(tmp_path, marks, ok):
    shutil.copy(ROOT / "tests/conftest.py", tmp_path)
    (tmp_path / "test_new.py").write_text(f"import pytest\n{marks}\ndef test_new(): pass\n")
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=tmp_path, capture_output=True
    )
    assert (r.returncode == 0) == ok


def test_routes_and_diff(tmp_path, monkeypatch):
    monkeypatch.setattr(policy, "CHECKOUT", tmp_path)
    monkeypatch.setattr(policy, "ROOT", tmp_path)
    (tmp_path / "scripts").mkdir()
    validator = tmp_path / "scripts/check_manual.py"
    validator.write_text("def validate(): pass")

    def commit():
        policy.git("add", "-A")
        policy.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "fixture",
        )
        return policy.git("rev-parse", "HEAD")

    policy.git("init")
    (tmp_path / "old.py").write_text("test")
    base = commit()
    (tmp_path / "old.py").rename(tmp_path / "README.md")
    head = commit()

    def push(branch, old):
        return policy.plan("push", dict(before=old, after=head), "refs/heads/" + branch, head)

    assert push("dev", base)["scope"] == "regular"
    base = head
    (tmp_path / "README.md").write_text("new")
    head = commit()
    assert push("main", base)["scope"] == "docs"
    assert push("dev", base)["required"] == ["windows"]
    assert push("main", base)["required"] == ["windows", "linux"]
    validator.unlink()
    assert push("main", base)["scope"] == "regular"
    validator.touch()
    assert push("dev", base)["scope"] == "regular"
    validator.write_text("def validate(): pass")
    for old in (head, "0" * 40, "a" * 40):
        assert push("main", old)["scope"] == "regular"
    assert (
        policy.plan(
            "merge_group",
            {"merge_group": dict(base_ref="refs/heads/main", base_sha=base, head_sha=head)},
            "",
            head,
        )["level"]
        == "main"
    )
    with pytest.raises(ValueError):
        push("feature", base)
    with pytest.raises(ValueError):
        policy.plan("push", dict(before=base, after=base), "refs/heads/main", head)
    base = head
    (tmp_path / "README.md").rename(tmp_path / "MANUAL.md")
    head = commit()
    assert push("main", base)["scope"] == "docs"
    base = head
    (tmp_path / "MANUAL.md").unlink()
    head = commit()
    assert push("dev", base)["scope"] == "docs"
    base = head
    (tmp_path / "README.md").write_text("new")
    (tmp_path / "code.py").touch()
    head = commit()
    assert push("dev", base)["scope"] == "regular"


def test_pr_merge_inputs(monkeypatch):
    base, source, merge = "a" * 40, "b" * 40, "c" * 40
    monkeypatch.setattr(policy, "git", lambda op, *_: f"{base} {source}" if op == "show" else merge)
    monkeypatch.setattr(policy, "changed", lambda *_: ["src/module.py"])
    pr = dict(base=dict(ref="main", sha=base), head=dict(sha=source))
    event = dict(number=12, pull_request=pr)
    ref = "refs/pull/12/merge"
    for snapshot in (None, "e" * 40, merge):
        pr["merge_commit_sha"] = snapshot
        assert policy.plan("pull_request", event, ref, merge)["level"] == "main"
    for bad_ref, sha in (("refs/pull/13/merge", merge), (ref, source)):
        with pytest.raises(ValueError):
            policy.plan("pull_request", event, bad_ref, sha)
    for field in ("base", "head"):
        with pytest.raises(ValueError):
            policy.plan(
                "pull_request",
                dict(number=12, pull_request={**pr, field: dict(ref="main", sha="d" * 40)}),
                ref,
                merge,
            )


@pytest.mark.skipif(os.name != "nt", reason="Git for Windows layouts")
@pytest.mark.parametrize("layout", ["cmd", "bin", "mingw64/bin"])
def test_windows_bash(tmp_path, monkeypatch, layout):
    root = tmp_path / "Git"
    bash = root / "bin/bash.exe"
    bash.parent.mkdir(parents=True)
    bash.touch()
    monkeypatch.setattr(shutil, "which", lambda _: str(root / layout / "git.exe"))
    assert Path(policy.bash_path()) == bash


def test_triggers_and_gate():
    wf = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    events = wf[True]
    assert events["pull_request"]["branches"] == ["main"]
    assert events["push"]["branches"] == ["dev", "main"]
    assert set(events) == {"pull_request", "push", "merge_group"}
    gate = wf["jobs"]["result"]
    assert "quality" in gate["name"] and gate["if"] == "always()"
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["checks"]["permissions"] == {"contents": "read", "actions": "read"}
    bash = policy.bash_path()
    assert bash
    env = dict(
        os.environ,
        WINDOWS="aa",
        LINUX="aa",
        PLAN="success",
        CHECKS="success",
        SCOPE="docs",
        LEVEL="main",
        HEAD_SHA="aa",
        GITHUB_SHA="aa",
        GITHUB_REF="refs/heads/main",
    )
    for fault in (
        {},
        {"LINUX": ""},
        {"WINDOWS": "wrong"},
        {"CHECKS": "failure"},
        {"CHECKS": "skipped"},
        {"CHECKS": "cancelled"},
        {"PLAN": ""},
        {"HEAD_SHA": "bb"},
        {"SCOPE": ""},
        {"LEVEL": "dev"},
    ):
        proc = subprocess.run([bash, "-ec", gate["steps"][0]["run"]], env=env | fault)
        assert bool(proc.returncode) == bool(fault)


@pytest.mark.parametrize("n,skipped", [(0, 0), (4, 4), (3, 1)])
def test_empty_report(tmp_path, n, skipped):
    import runpy

    path = tmp_path / "junit.xml"
    path.write_text(f'<testsuites><testsuite tests="{n}" skipped="{skipped}"/></testsuites>')
    verify = runpy.run_path(str(ROOT / "scripts/check.py"))["validate_report"]
    if n == skipped:
        with pytest.raises(ValueError):
            verify(path)
    else:
        assert verify(path) == n - skipped


@pytest.mark.regression
def test_full_discovery_only():
    assert "regression" in (ROOT / "pyproject.toml").read_text()


@pytest.mark.component
def test_incomplete_diff(monkeypatch):
    monkeypatch.setattr(policy.subprocess, "check_output", lambda *a, **kw: b"README.md")
    assert policy.changed("a" * 40) == []
