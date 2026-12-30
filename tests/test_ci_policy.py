"""Offline scheduling, artifact tampering and release replay regressions."""

import importlib.util
import os
import re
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


def test_six_task_manual_scope(monkeypatch):
    text = (ROOT / "MANUAL.md").read_text(encoding="utf8").strip()
    assert policy.docs_only(["MANUAL.md"])
    target = re.search(r"\bv\d+\.\d+\.\d+\b", text.splitlines()[0])
    assert target
    monkeypatch.setattr(policy, "git", lambda *_: text.replace(target[0][1:], "9.99.999"))
    assert policy.docs_only(["MANUAL.md"], "base")
    assert not policy.docs_only(["MANUAL.md", "README.md"], "base")
    monkeypatch.setattr(policy, "git", lambda *_: text.replace("-Workspace", "-Unsafe"))
    assert not policy.docs_only(["MANUAL.md"], "base")
    assert not policy.manual_facts_only(text, text.replace("3.12.14", "3.13.0"))


def test_routes_and_diff(tmp_path, monkeypatch):
    monkeypatch.setattr(policy, "CHECKOUT", tmp_path)
    monkeypatch.setattr(policy, "ROOT", tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "scripts/check_secrets.py").write_text("pass")
    (tmp_path / "tests/test_manual.py").write_text("pass")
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

    def queued(branch, old):
        group = dict(
            base_ref="refs/heads/" + branch,
            base_sha=old,
            head_sha=head,
            head_ref="refs/heads/queue",
        )
        return policy.plan("merge_group", dict(merge_group=group), group["head_ref"], head)

    assert queued("dev", base)["scope"] == "regular"
    base = head
    (tmp_path / "README.md").write_text("new\n```powershell\nscripts/check.py\n```")
    head = commit()
    assert queued("main", base)["scope"] == "docs"
    assert queued("dev", base)["required"] == ["windows"]
    assert queued("main", base)["required"] == ["windows", "linux"]
    doc = tmp_path / "README.md"
    original = doc.read_text(encoding="utf8")
    for language, scope in [("bash", "docs"), ("unsupported", "regular")]:
        doc.write_text(original + f"\n```{language}\nif then\n```\n")
        assert policy.docs_only(["README.md"]) == (scope == "docs")
    doc.write_text(original)
    validator.unlink()
    assert queued("main", base)["scope"] == "regular"
    validator.touch()
    assert queued("dev", base)["scope"] == "regular"
    validator.write_text("def validate(): pass")
    for old in (head, "a" * 40):
        assert queued("main", old)["scope"] == "regular"
    with pytest.raises(ValueError):
        queued("main", "0" * 40)
    with pytest.raises(ValueError):
        policy.plan(
            "merge_group",
            dict(
                merge_group=dict(
                    base_ref="refs/heads/dev", base_sha=base, head_sha=base, head_ref="queue"
                )
            ),
            "queue",
            head,
        )
    with pytest.raises(ValueError):
        queued("feature", base)
    with pytest.raises(ValueError):
        policy.plan("push", dict(before=base, after=base), "refs/heads/main", head)
    base = head
    (tmp_path / "README.md").rename(tmp_path / "MANUAL.md")
    head = commit()
    assert queued("main", base)["scope"] == "regular"
    base = head
    (tmp_path / "MANUAL.md").unlink()
    head = commit()
    assert queued("dev", base)["scope"] == "regular"
    base = head
    (tmp_path / "README.md").write_text("new\n```powershell\nscripts/check.py\n```")
    (tmp_path / "code.py").touch()
    head = commit()
    assert queued("dev", base)["scope"] == "regular"


def test_same_tree_advance_needs_live_check(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_release as vr

    monkeypatch.setattr(policy, "CHECKOUT", tmp_path)
    git = policy.git
    git("init", "-q")
    tree = git("write-tree")

    def commit(name, *parents):
        return git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "commit-tree",
            tree,
            "-m",
            name,
            *[arg for p in parents for arg in ("-p", p)],
        )

    base = commit("base")
    source = commit("source", base)
    head = commit("candidate", base, source)
    git("checkout", "-q", "--detach", head)
    pr = dict(base=dict(ref="main", sha=base), head=dict(sha=source, ref="dev"))
    event = dict(number=12, pull_request=pr)
    plan = policy.candidate_plan(
        policy.plan("pull_request", event, "refs/pull/12/merge", head), event
    )
    git("update-ref", "refs/heads/main", base)
    git("update-ref", "refs/heads/dev", source)

    def request(key):
        if key == "git/ref/heads/main":
            return dict(object=dict(sha=git("rev-parse", "refs/heads/main")))
        if key == "pulls/12":
            return dict(
                number=12,
                state="open",
                merged=False,
                merge_commit_sha=head,
                base=pr["base"],
                head=dict(
                    ref="dev", repo={"full_name": vr.REPO}, sha=git("rev-parse", "refs/heads/dev")
                ),
            )
        assert key == "commits/" + head
        return dict(
            sha=head, parents=[dict(sha=base), dict(sha=source)], commit=dict(tree=dict(sha=tree))
        )

    monkeypatch.setattr(vr, "request", request)
    run = {"head_branch": "dev"}
    vr.verify_current(plan, run)
    for branch, old in [("main", base), ("dev", source)]:
        git("update-ref", "refs/heads/" + branch, commit("advance", old))
        assert policy.plan("pull_request", event, "refs/pull/12/merge", head)["head"] == head
        with pytest.raises(ValueError):
            vr.verify_current(plan, run)
        git("update-ref", "refs/heads/" + branch, old)
        vr.verify_current(plan, run)


@pytest.mark.parametrize("size", [40, 64])
def test_pr_merge_inputs(monkeypatch, size):
    base, source, merge = "a" * size, "b" * size, "c" * size
    monkeypatch.setattr(policy, "git", lambda op, *_: f"{base} {source}" if op == "show" else merge)
    monkeypatch.setattr(policy, "changed", lambda *_: ["src/module.py"])
    pr = dict(base=dict(ref="main", sha=base), head=dict(sha=source, ref="dev"))
    event = dict(number=12, pull_request=pr)
    ref = "refs/pull/12/merge"
    for snapshot in (None, "e" * 40, merge):
        pr["merge_commit_sha"] = snapshot
        assert policy.plan("pull_request", event, ref, merge)["level"] == "main"
    pr["head"]["ref"] = "feature/sync"
    with pytest.raises(ValueError):
        policy.plan("pull_request", event, ref, merge)
    pr["base"]["ref"] = "dev"
    assert policy.plan("pull_request", event, ref, merge)["level"] == "dev"
    pr["base"]["ref"] = "main"
    pr["head"]["ref"] = "dev"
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


@pytest.mark.parametrize("branch", ["dev", "main"])
def test_project_pr_rules(branch):
    import json

    config = ROOT / ".github"
    wf = yaml.safe_load((config / "workflows/ci.yml").read_text(encoding="utf8"))
    policy = json.loads((config / f"rulesets/{branch}.json").read_text(encoding="utf8"))
    assert policy["target"] == "branch" and policy["enforcement"] == "active"
    assert policy["conditions"]["ref_name"] == {"include": [f"refs/heads/{branch}"], "exclude": []}
    assert policy["bypass_actors"] == []
    rules = {rule["type"]: rule.get("parameters") for rule in policy["rules"]}
    assert {"deletion", "non_fast_forward"} <= rules.keys()
    assert rules["pull_request"]["required_approving_review_count"] == 0
    assert rules["pull_request"]["allowed_merge_methods"] == ["merge"]
    required = rules["required_status_checks"]
    assert required["strict_required_status_checks_policy"]
    assert required["required_status_checks"] == [{"context": "quality", "integration_id": 15368}]
    assert [k for k, job in wf["jobs"].items() if job.get("name") == "quality"] == ["result"]
    steps = wf["jobs"]["checks"]["steps"]
    entry = next(s for s in steps if s.get("name") == "Run selected PR tests")
    assert f"./scripts/ci/{branch}.ps1" in entry["run"]
    scripts = ROOT / "scripts/ci"
    assert f"-Level {branch}" in (scripts / f"{branch}.ps1").read_text(encoding="utf8")
    for path in scripts.glob("*.ps1"):
        assert "_NOT_CONFIGURED" not in path.read_text(encoding="utf8")


def test_triggers_and_gate():
    wf = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf8"))
    events = wf[True]
    assert events["pull_request"]["branches"] == ["dev", "main"]
    assert set(events["pull_request"]["types"]) == {"opened", "reopened", "synchronize"}
    assert set(events) == {"pull_request", "merge_group"}
    gate = wf["jobs"]["result"]
    assert "quality" in gate["name"] and gate["if"] == "always()"
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["checks"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "pull-requests": "read",
    }
    bash = policy.bash_path()
    assert bash
    env = dict(
        os.environ,
        TARGET_BRANCH="main",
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
    assert "regression" in (ROOT / "pyproject.toml").read_text(encoding="utf8")


@pytest.mark.component
def test_incomplete_diff(monkeypatch):
    monkeypatch.setattr(policy.subprocess, "check_output", lambda *a, **kw: b"README.md")
    assert policy.changed("a" * 40) == []


@pytest.mark.parametrize("fault", ["missing", "zero", "failed", "stale", "platform", "ok"])
def test_each_category_required(tmp_path, monkeypatch, fault):
    import json

    wf = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf8"))
    step = next(s for s in wf["jobs"]["checks"]["steps"] if s.get("id") == "report")
    code = step["run"].split("\n", 1)[1].rsplit("\nPY", 1)[0]
    monkeypatch.chdir(tmp_path)
    for k, v in dict(
        LEVEL="dev", SCOPE="docs", GITHUB_OUTPUT=str(tmp_path / "report"), GITHUB_SHA="sha"
    ).items():
        monkeypatch.setenv(k, v)
    reports = tmp_path / ".cache/validation"
    reports.mkdir(parents=True)
    groups = dict(unit={"tests": 7, "exit": 0})
    if fault != "missing":
        groups["component"] = {"tests": 0 if fault == "zero" else 1, "exit": int(fault == "failed")}
    data = dict(
        run=os.getenv("GITHUB_RUN_ID"),
        attempt="invalid" if fault == "stale" else os.getenv("GITHUB_RUN_ATTEMPT"),
        os="other" if fault == "platform" else sys.platform,
        categories=groups,
        steps=[{"exit": 0}],
        tests=8,
        sha="sha",
        level="dev",
        scope="docs",
    )
    (reports / "dev.json").write_text(json.dumps(data))
    assert bool(subprocess.run([sys.executable, "-c", code]).returncode) == (fault != "ok")


@pytest.mark.parametrize("fault", ["ok", "shadow", "version", "system", "lock", "entry"])
def test_clean_install(monkeypatch, tmp_path, fault):
    uv = tmp_path / "uv"
    # setup-uv reports .../uv even when Windows resolves it to .../uv.exe.
    binary = uv.with_suffix(".exe") if os.name == "nt" else uv
    found = tmp_path / "other" / binary.name if fault == "shadow" else binary
    monkeypatch.setattr(policy.shutil, "which", lambda _: str(found))
    monkeypatch.setattr(policy, "git", lambda *_: "lock")
    calls = []

    def run(*cmd):
        calls.append(cmd)
        if "--version" in cmd:
            assert cmd[0] == binary
            return "uv 0.12.9" if fault == "version" else "uv 0.12.23"
        if "-c" in cmd:
            return str(tmp_path if fault == "system" else tmp_path / "managed/cpython")
        if "sync" in cmd:
            assert "--locked" in cmd and "--managed-python" in cmd
            if fault == "lock":
                raise ValueError("lock")
        if "--project-root" in cmd and fault == "entry":
            raise ValueError("entry")

    if fault == "ok":
        policy.check_toolchain(tmp_path, uv, run)
        assert "--project-root" in calls[-1]
    else:
        with pytest.raises(ValueError):
            policy.check_toolchain(tmp_path, uv, run)


def test_plan_inputs(tmp_path, monkeypatch):
    import json
    import runpy

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    v = runpy.run_path(str(ROOT / "scripts/verify_release.py"))
    a, b, c, d, e = [x * 40 for x in "abcde"]
    p = dict(level="main", scope="docs", event="merge_group", base=a, head=e)
    monkeypatch.setattr(
        policy, "git", lambda op, *args: f"{e} {c} {d}\n{c} {a} {b}" if op == "rev-list" else d
    )
    plan = policy.candidate_plan(p, {})
    assert plan["scope"] == "docs"
    assert plan["sources"] == [b, d]
    raw = v["canonical"](plan)
    assert raw == v["canonical"](dict(reversed(list(plan.items()))))
    for key in plan:
        assert v["digest"](raw) != v["digest"](v["canonical"]({**plan, key: "different"}))
    assert json.loads(raw)["inputs"]["tree"] == d
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf8")
    assert "checks ${{ matrix.os }} ${{ needs.plan.outputs.digest }}" in text
    assert "name: quality" in text


@pytest.mark.parametrize("level", ["dev", "main"])
def test_wrapper_failure_outside_repository(tmp_path, level):
    scripts = tmp_path / "scripts/ci"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / f"scripts/ci/{level}.ps1", scripts)
    (scripts / "pr.ps1").write_text("param($Level)\nWrite-Output $Level\nexit 19")
    p = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(scripts / f"{level}.ps1")],
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert p.returncode == 19 and p.stdout.strip() == level


def test_original_record_precedes_project_code():
    wf = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf8"))
    steps = wf["jobs"]["plan"]["steps"]
    record, preserve = steps[1:3]
    assert (
        record["if"]
        == preserve["if"]
        == "github.event_name == 'pull_request' && github.base_ref == 'main'"
    )
    assert record["name"] == "Record third-layer candidate"
    assert preserve["name"] == "Preserve third-layer candidate"
    assert (
        preserve["with"]["name"] == "pr-candidate-v1-${{ github.run_id }}-${{ github.run_attempt }}"
    )
    assert preserve["with"]["path"] == "${{ runner.temp }}/candidate.json"
    assert steps[3]["id"] == "select"
    assert "scripts/ci_policy.py" in steps[3]["run"]


def test_local_template_inputs_are_checked(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import check_secrets
    import ci_checks

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.setattr(ci_checks, "ROOT", tmp_path)
    monkeypatch.setattr(check_secrets, "ROOT", tmp_path)
    monkeypatch.setattr(ci_checks, "changed", lambda *_: [])
    monkeypatch.setattr(ci_checks, "command", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["ci_checks.py", "docs", "--all", "--base", "HEAD"])
    for name in (
        "GEMINI.md",
        "windows-enterprise-runtime/IT-MANUAL.md",
        "changes/test/specs/example/spec.md",
        "specs/example/spec.md",
    ):
        doc = tmp_path / name
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("[missing](missing.md)\n" + "ghp_" + "a" * 35, encoding="utf8")
        with pytest.raises(ValueError, match="Broken or unversioned"):
            ci_checks.main()
        with pytest.raises(SystemExit, match="Potential secrets"):
            check_secrets.main()
        doc.write_text("ok", encoding="utf8")
    ci_checks.main()
    check_secrets.main()
