"""CI-05. Local GitHub records only."""

import io
import json
import os
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release as rel  # noqa: E402
import verify_release as v  # noqa: E402

pytestmark = pytest.mark.component
TAG = "v0.1.15"  # Last five-asset release. Signed batches are covered separately.
SHA = "a" * 40
DEF = "d" * 40


@pytest.mark.parametrize(
    "path,accept",
    [
        ("actions/artifacts/42/zip", "application/vnd.github+json"),
        ("releases/assets/42", "application/octet-stream"),
    ],
)
def test_binary_download_accept(monkeypatch, path, accept):
    monkeypatch.delenv("GH_TOKEN", raising=False)

    def download(request, timeout):
        assert request.get_header("Authorization") is None
        assert request.get_header("Accept") == accept
        return io.BytesIO(b"PK\x03\x04")

    monkeypatch.setattr(v.urllib.request, "urlopen", download)
    assert v.request(path, binary=True) == b"PK\x03\x04"


@pytest.fixture
def batch(monkeypatch):
    return make_batch(monkeypatch)


v1_steps = [
    "Record third-layer candidate",
    "Preserve third-layer candidate",
    "Select project checks",
]
artifact_list = "actions/runs/1/artifacts?per_page=100"


def install_original(api, plan, **updates):
    record = dict(
        schema="pr-candidate-v1",
        repository=v.REPO,
        run="1",
        attempt="3",
        pr=str(plan["pr"]),
        base=plan["base"],
        head=plan["sources"][0],
        candidate=plan["head"],
        tree=plan["inputs"]["tree"],
    )
    record.update(updates)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("candidate.json", v.canonical(record))
    raw = api["actions/artifacts/12/zip"] = buf.getvalue()
    item = dict(
        id=12,
        name="pr-candidate-v1-1-3",
        expired=False,
        workflow_run={"id": 1},
        digest="sha256:" + v.digest(raw),
    )
    api[artifact_list] = dict(total_count=1, artifacts=[item])
    return item


def set_jobs(api, plan):
    data = api["actions/runs/1/attempts/3/jobs?per_page=100"]
    names = [
        "quality",
        "plan",
        *[f"checks {os}-latest {v.digest(v.canonical(plan))}" for os in ("windows", "ubuntu")],
    ]
    data["jobs"] = [
        dict(data["jobs"][0], name=name, id=i + 41, head_sha=api["actions/runs/1"]["head_sha"])
        for i, name in enumerate(names)
    ]
    for job in data["jobs"]:
        job["steps"] = []
        if job["name"] == "quality":
            job["steps"].append(dict(name="Require actual successful checks", conclusion="success"))
        if job["name"] == "plan":
            job["steps"] = [
                dict(name=name, conclusion="success", number=i)
                for i, name in enumerate(v1_steps, 2)
            ]
        if job["name"].startswith("checks "):
            job["steps"] = [
                dict(name="Run selected PR tests", conclusion="success"),
                dict(
                    name="Verify clean managed installation (main integration)",
                    conclusion="success"
                    if plan["branch"] == "main" and plan["scope"] == "regular"
                    else "skipped",
                ),
            ]
    data["total_count"] = len(names)


@pytest.mark.parametrize("queue", [False, True])
@pytest.mark.parametrize("branch", ["dev", "main"])
def test_live_candidate(batch, branch, queue):
    api, _, info = batch
    plan = info["candidate"]["plan"]
    head, source = plan["head"], plan["sources"][0]
    base = plan["base"]
    plan["branch"] = branch
    run = api["actions/runs/1"]
    pr = api["pulls/7"]
    pr.update(state="open", merged=False, merge_commit_sha=head)
    pr["base"].update(ref=branch, sha=base)
    if branch == "dev":
        run["head_branch"] = pr["head"]["ref"] = "feature/sync"
    live = api["git/ref/heads/" + branch] = {"object": {"sha": base}}
    commit = api["commits/" + head] = dict(api["commits/" + SHA], sha=head)
    if queue:
        plan.update(pr=None, event="merge_group", sources=[DEF, source])
        run.update(
            event="merge_group", head_sha=head, head_branch="gh-readonly-queue/" + branch + "/group"
        )
        ref = api["git/ref/heads/" + run["head_branch"]] = {"object": {"sha": head}}
        commit["parents"][0]["sha"] = SHA
        api["commits/" + SHA]["parents"] = [dict(sha=base), dict(sha=DEF)]
    set_jobs(api, plan)

    def check():
        return v.verify_candidate(1, None, plan, branch, before_merge=True)

    assert check()["plan"] == plan
    tests = api["actions/runs/1/attempts/3/jobs?per_page=100"]["jobs"][2]["steps"][0]
    tests["conclusion"] = "skipped"
    with pytest.raises(ValueError):
        check()
    tests["conclusion"] = "success"
    for obj, key in [(live["object"], "sha")] + (
        [(ref["object"], "sha"), (commit["parents"][1], "sha")]
        if queue
        else [(pr["head"], "sha"), (pr, "merge_commit_sha"), (pr["base"], "sha")]
    ):
        old = obj[key]
        obj[key] = "9" * 40
        with pytest.raises(ValueError):
            check()
        obj[key] = old
        assert check()["plan"] == plan
    if not queue:
        original = run.pop("head_branch")
        with pytest.raises(ValueError):
            check()
        run["head_branch"] = "feature/other"
        with pytest.raises(ValueError):
            check()
        run["head_branch"] = original
        if branch == "dev":
            run["head_branch"] = pr["head"]["ref"] = "feature/normal"
            assert check()["plan"] == plan
        pr["state"] = "closed"
        with pytest.raises(ValueError):
            check()
        pr["state"] = "open"
    with pytest.raises(ValueError):
        v.verify_candidate(1, None, plan, branch, before_merge=True, attempt=0)
    del api["git/ref/heads/" + branch]
    with pytest.raises(KeyError):
        check()


def make_batch(monkeypatch, merged_plan=None):
    monkeypatch.setenv("CANDIDATE_ATTEMPT", "3")
    monkeypatch.setenv("GITHUB_SHA", DEF)
    fresh = v.evidence_format(TAG, SHA) == 3
    prefix = v.PACKAGE.replace("-", "_") + "-" + TAG[1:]
    files = {prefix + ".tar.gz": b"source", prefix + "-py3-none-any.whl": b"wheel"}
    if v.windows_required(TAG):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            if v.signed_record_required(TAG):
                z.writestr("release-key.txt", os.environ["EIR_RELEASE_MODULUS"])
            z.writestr("scripts/maintenance-entry.ps1", b"entry")
            for name in ("pyproject.toml", "uv.lock", "runtime.txt"):
                z.writestr(name, b"sample")
            z.writestr(prefix + "-py3-none-any.whl", b"wheel")
        files[v.windows_name(TAG)] = buf.getvalue()
    if v.installer_required(TAG):
        files[v.installer_name(TAG)] = b"frozen exe"
    digest = v.digest(v.canonical(v.manifest(TAG, files)))
    api = {}
    for i, name, sha, event, wf in [
        (1, "quality", SHA, "push", "ci"),
        (2, f"validate / verify {SHA} {digest}", DEF, "workflow_dispatch", "release"),
    ]:
        path = f"actions/runs/{i}"
        api[path] = dict(
            id=i,
            repository=dict(full_name=v.REPO),
            path=f".github/workflows/{wf}.yml",
            run_attempt=3,
            head_sha=sha,
            event=event,
            head_branch="main",
            created_at="2025-12-31T00:00:00Z",
            status="completed",
            conclusion="success",
        )
        api[path + "/attempts/3"] = api[path]
        api[path + "/attempts/3/jobs?per_page=100"] = dict(
            total_count=1,
            jobs=[
                dict(
                    name=name,
                    conclusion="success",
                    run_id=i,
                    run_attempt=3,
                    head_sha=sha,
                    id=i + 40,
                    completed_at="2026-01-01T00:00:00Z",
                )
            ],
        )
    api["actions/artifacts/42"] = dict(
        id=42, expired=False, name="packages-3", workflow_run=dict(id=2)
    )
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        for name, data in files.items():
            f.writestr(name, data)
    api["actions/artifacts/42/zip"] = z.getvalue()
    monkeypatch.setattr(v, "request", lambda path, *a, **kw: api[path])
    candidate = 1
    if TAG != "v0.1.10":
        base, source, head, tree = [x * 40 for x in "bcef"]
        plan = dict(
            event="pull_request",
            branch="main",
            scope="regular",
            base=base,
            head=head,
            sources=[source],
            pr=7,
            inputs=v.build_inputs(tree),
        )
        if merged_plan:
            plan = merged_plan
            base, source, tree = plan["base"], plan["sources"][0], plan["inputs"]["tree"]
        run = api["actions/runs/1"]
        run.update(event="pull_request", head_sha=source, head_branch="dev")
        api["commits/" + SHA] = dict(
            sha=SHA, parents=[dict(sha=base), dict(sha=source)], commit=dict(tree=dict(sha=tree))
        )
        api[f"pulls/{plan['pr']}"] = dict(
            number=plan["pr"],
            merged=True,
            merged_at="2026-01-02T00:00:00Z",
            created_at="2025-12-30T00:00:00Z",
            merge_commit_sha=SHA,
            base=dict(ref="main"),
            head=dict(sha=source, ref="dev", repo=dict(full_name=v.REPO)),
        )
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("candidate.json", v.canonical(plan))
        api["actions/artifacts/11/zip"] = z.getvalue()
        api["actions/runs/1/artifacts?name=candidate-3"] = dict(
            total_count=1,
            artifacts=[dict(name="candidate-3", expired=False, id=11, workflow_run={"id": 1})],
        )
        set_jobs(api, plan)
        if fresh:
            install_original(api, plan)
            api["commits/" + source] = dict(sha=source, commit=dict(tree=dict(sha=tree)))
            run.update(head_repository=dict(full_name=v.REPO))
            api[f"pulls/{plan['pr']}"]["base"].update(sha=base, repo=dict(full_name=v.REPO))
        candidate = (
            v.verify_candidate(1, SHA)
            if fresh
            else v.verify_candidate(1, SHA, plan, legacy=True, replay={})
        )
        extra = [
            "validate / build",
            *[
                f"validate / {g} ({o}-latest)"
                for g in ("full", "install")
                for o in ("windows", "ubuntu")
            ],
        ]
        data = api["actions/runs/2/attempts/3/jobs?per_page=100"]
        if fresh:
            extra.append("release-quality")
            data["jobs"][0]["name"] += " 1-3 42"
        data["jobs"].extend(
            [dict(data["jobs"][0], name=name, id=60 + i) for i, name in enumerate(extra)]
        )
        data["total_count"] = len(data["jobs"])
        if fresh:
            for job in data["jobs"]:
                name = job["name"]
                if " / full " in name:
                    job["steps"] = [
                        dict(name="Run preflight and full regression", conclusion="success"),
                    ]
                else:
                    names = ["Verify frozen packages"]
                    if " / install " in name:
                        names.append("Test both frozen packages end to end")
                        if "windows" in name:
                            names.append("Verify historical upgrades and rollbacks")
                            if v.installer_required(TAG):
                                names.append("Prepare pinned bootstrap runtime")
                    elif name == "validate / build":
                        names = ["Build once"]
                    elif name == "release-quality":
                        names = ["Require the verified frozen artifact"]
                    job["steps"] = [dict(name=s, conclusion="success") for s in names]
    if fresh:
        path = "actions/runs/5/attempts/1"
        api[path] = dict(api["actions/runs/2"], id=5, run_attempt=1)
        api[path + "/jobs?per_page=100"] = dict(
            total_count=1,
            jobs=[
                dict(
                    id=88,
                    run_id=5,
                    run_attempt=1,
                    head_sha=DEF,
                    name=f"publish {TAG} {SHA} 2-3",
                    status="completed",
                    conclusion="success",
                )
            ],
        )
    info = v.evidence(
        TAG,
        SHA,
        files,
        candidate,
        2,
        DEF,
        42,
        release_attempt=3,
        publication={"run_id": 5, "attempt": 1} if fresh else None,
    )
    assets = []
    for i, (name, data) in enumerate(
        sorted(
            (files | {v.EVIDENCE: v.canonical(info)}).items(),
            key=lambda pair: pair[0].endswith(".zip"),
        )
    ):
        api[f"releases/assets/{i}"] = data
        assets.append(dict(name=name, id=i, size=len(data), digest="sha256:" + v.digest(data)))
    record = dict(
        id=78,
        tag_name=TAG,
        draft=True,
        prerelease=False,
        assets=assets,
        target_commitish=SHA,
        body=f"Validated {TAG} from {SHA}. See release-evidence.json.",
        name=TAG,
        published_at="2026-12-12T00:00:00Z",
    )
    api["releases/tags/" + TAG] = record
    api["commits/" + TAG] = dict(sha=SHA)
    return api, record, info


@pytest.mark.parametrize(
    "fault",
    [
        "pr",
        "branch",
        "sha",
        "path",
        "missing",
        "failed",
        "attempt",
        "asset",
        "extra",
        "expired",
        "public",
        "notes",
        "unknown",
        "ok",
    ],
)
def test_draft(batch, monkeypatch, fault):
    api, r, info = batch
    main = api["actions/runs/1"]
    job = api["actions/runs/2/attempts/3/jobs?per_page=100"]["jobs"][0]
    if fault == "pr":
        main["event"] = "push"
    if fault == "branch":
        api["pulls/7"]["base"]["ref"] = "dev"
    if fault == "sha":
        main["head_sha"] = DEF
    if fault == "path":
        main["path"] = "other"
    if fault == "missing":
        job["name"] = "bad"
    if fault == "failed":
        job["conclusion"] = "failure"
    if fault == "attempt":
        job["run_attempt"] = 1
    if fault == "asset":
        api["releases/assets/1"] = b"other"
    if fault == "extra":
        r["assets"].append(r["assets"][0])
    if fault == "expired":
        api["actions/artifacts/42"]["expired"] = True
    if fault == "public":
        r["draft"] = False
    if fault == "notes":
        r["body"] = "unexpected"
    calls = []

    def edit(*args):
        calls.append(args)
        if fault == "unknown":
            raise TimeoutError
        r["draft"] = False

    monkeypatch.setattr(rel, "gh", edit)
    if fault == "ok":
        rel.publish(TAG, SHA, 1, r, False)
        assert not calls
        rel.publish(TAG, SHA, 1, r, True)
        assert v.official(TAG, SHA)[0] == info and len(calls) == 1
    else:
        with pytest.raises((ValueError, TimeoutError)):
            rel.publish(TAG, SHA, 1, r, True)
        assert len(calls) == int(fault == "unknown")


@pytest.mark.parametrize("version", ["0.1.11", "0.2.4"])
def test_candidate_version(version):
    import runpy

    tag = runpy.run_path(str(ROOT / "tests/upgrade_roundtrip.py"))["candidate_tag"]
    assert tag(f'[project]\nversion="{version}"') == "v" + version


def rerun(api, number):
    key = f"actions/runs/{number}"
    api[key] = dict(api[key], run_attempt=4, conclusion="success")
    api[key + "/attempts/4"] = api[key]
    original = api[key + "/attempts/3/jobs?per_page=100"]
    api[key + "/attempts/4/jobs?per_page=100"] = dict(
        original, jobs=[dict(j, run_attempt=4, id=j["id"] + 100) for j in original["jobs"]]
    )
    return key + "/attempts/3"


@pytest.mark.parametrize("tag", ["v0.1.10", "v0.1.11", "v0.1.12", "v0.1.13"])
@pytest.mark.parametrize("number", [1, 2])
def test_frozen_attempt_survives_rerun(monkeypatch, tag, number):
    monkeypatch.setattr(sys.modules[__name__], "TAG", tag)
    api, record, info = make_batch(monkeypatch)
    if tag in ("v0.1.11", "v0.1.12"):
        plan = info["candidate"]["plan"]
        old_digest = v.digest(v.canonical(plan))
        del plan["scope"]
        new_digest = v.digest(v.canonical(plan))
        jobs = info["candidate"]["jobs"]
        info["candidate"]["jobs"] = {k.replace(old_digest, new_digest): i for k, i in jobs.items()}
        raw = api["releases/assets/2"] = v.canonical(info)
        record["assets"][2].update(size=len(raw), digest="sha256:" + v.digest(raw))
        for job in v.jobs_for(1, 3):
            job["name"] = job["name"].replace(old_digest, new_digest)
            job.pop("steps", None)
        api["actions/runs/1"].pop("head_branch")
    old = rerun(api, number)
    if tag != "v0.1.10":
        rel.publish(tag, SHA, 1, record, False)
    record["draft"] = False
    assert v.official(tag, SHA)[0] == info
    job = api[old + "/jobs?per_page=100"]["jobs"][0]
    for field, value in [
        ("conclusion", "failure"),
        ("run_attempt", 4),
        ("id", 900),
        ("head_sha", "0" * 40),
    ]:
        original = job[field]
        job[field] = value
        with pytest.raises(ValueError):
            v.official(tag, SHA)
        job[field] = original
    del api[old]
    with pytest.raises(KeyError):
        v.official(tag, SHA)


@pytest.mark.parametrize("tag", ["v0.1.10", "v0.1.11", "v0.1.12", "v0.1.13"])
@pytest.mark.parametrize("conclusion", ["failure", "cancelled", None])
def test_frozen_release_requires_success(monkeypatch, tag, conclusion):
    monkeypatch.setattr(sys.modules[__name__], "TAG", tag)
    api, record, _ = make_batch(monkeypatch)
    original = rerun(api, 2)
    api[original].update(status="completed", conclusion=conclusion)
    # All verification jobs and the later attempt still succeeded.
    record["draft"] = False
    with pytest.raises(ValueError):
        v.official(tag, SHA)
    if tag != "v0.1.10":
        record["draft"] = True
        monkeypatch.setattr(rel, "gh", lambda *a: pytest.fail("must not publish"))
        with pytest.raises(ValueError):
            rel.publish(tag, SHA, 1, record, True)


def validate_matrix(wf):
    jobs = wf["jobs"]
    assert jobs["build"]["needs"] == "full" and jobs["install"]["needs"] == "build"
    assert set(jobs["summary"]["needs"]) == {"full", "build", "install"}
    for group in ("install", "full"):
        assert set(jobs[group]["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    assert str(jobs).count("release.ps1 -Stage build") == 1
    assert "uv build" not in str(jobs)
    assert "needs.build.outputs.artifact" in str(jobs["install"])
    return True


def test_contract():
    def read(name):
        return yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf8"))

    assert read("release")[True]["workflow_dispatch"]["inputs"]["action"]["default"] == "validate"
    assert read("release")["jobs"]["publish"]["environment"] == "release"
    assert list(read("validate")[True]) == ["workflow_call"]
    assert read("validate")["permissions"]["contents"] == "read"
    inputs = read("release")[True]["workflow_dispatch"]["inputs"]
    assert not inputs["candidate_run_id"].get("required") and "main_run_id" not in inputs
    assert not inputs["quality_run_id"].get("required")
    assert (
        "inputs.quality_run_id || inputs.candidate_run_id"
        in read("release")["jobs"]["validate"]["with"]["candidate"]
    )
    assert "inputs.candidate_run_id" in read("release")["env"]["CANDIDATE_RUN"]
    assert "inputs.quality_run_id" in read("release")["env"]["QUALITY_RUN_ID"]
    assert validate_matrix(read("validate"))
    assert "validate" not in read("ci")["jobs"]
    validate = (ROOT / ".github/workflows/validate.yml").read_text(encoding="utf8")
    entry = (ROOT / "scripts/ci/release.ps1").read_text(encoding="utf8")
    for stage in ("full", "build", "install"):
        steps = read("validate")["jobs"][stage]["steps"]
        assert any(s.get("run") == f"./scripts/ci/release.ps1 -Stage {stage}" for s in steps)
    assert "scripts/check.py --level release" in entry
    assert entry.count("uv build") == 1 and "scripts/verify_candidate_install.py dist" in entry
    assert "pip-audit" in entry and "workflow_dispatch" in entry
    assert inputs["action"]["options"] == ["validate", "draft", "publish", "resume"]
    jobs = read("release")["jobs"]
    assert jobs["verify"]["name"] == "release-quality"
    assert jobs["publish"]["name"] == (
        "publish ${{ inputs.tag }} ${{ inputs.target_sha }} "
        "${{ inputs.validation_run_id }}-${{ inputs.validation_attempt }}"
    )
    for workflow, group, names in [
        (
            "ci",
            "checks",
            ["Verify clean managed installation (main integration)", "Run selected PR tests"],
        ),
        ("ci", "result", ["Require actual successful checks"]),
        (
            "validate",
            "full",
            ["Run preflight and full regression"],
        ),
        ("validate", "build", ["Build once"]),
        (
            "validate",
            "install",
            [
                "Verify frozen packages",
                "Test both frozen packages end to end",
                "Verify historical upgrades and rollbacks",
            ],
        ),
        ("validate", "summary", ["Verify frozen packages"]),
        ("release", "verify", ["Require the verified frozen artifact"]),
    ]:
        actual = [step.get("name") for step in read(workflow)["jobs"][group]["steps"]]
        assert all(actual.count(name) == 1 for name in names)
    assert jobs["publish"]["environment"] == "release"
    assert "inputs.action != 'validate'" in jobs["publish"]["if"]
    assert jobs["validate"]["if"] == "inputs.action == 'validate'"
    assert jobs["publish"]["needs"] == "plan"
    assert "scripts/check.py --level e2e" in entry
    assert read("release")["permissions"]["contents"] == "read"
    assert [k for k, j in jobs.items() if j.get("permissions", {}).get("contents") == "write"] == [
        "publish"
    ]
    assert "v0.1.12" in validate
    assert "needs.validate.result" in str(jobs["verify"])
    assert "'v0.1.7','v0.1.8','v0.1.9','v0.1.10','v0.1.11'" in validate
    assert "--candidate $env:TARGET" in validate
    assert "uv build" not in str(read("release")["jobs"]["publish"])
    assert set(read("release")[True]) == {"workflow_dispatch"}
    with pytest.raises(ValueError):
        v.packages(TAG, {v.EVIDENCE: b"bad"})


def test_history(monkeypatch):
    for version, sha in v.HISTORY.items():
        tag = "v" + version
        record = dict(tag_name=tag, draft=False, prerelease=False, published_at="date")
        api = {"releases/tags/" + tag: record, "commits/" + tag: {"sha": sha}}
        monkeypatch.setattr(v, "request", api.__getitem__)
        assert v.official(tag, sha)[0]["format"] == 0
        for key in ("draft", "prerelease"):
            record[key] = True
            with pytest.raises(ValueError):
                v.official(tag, sha)
            record[key] = False
        api["commits/" + tag]["sha"] = DEF
        with pytest.raises(ValueError):
            v.official(tag, sha)

        with pytest.raises(ValueError):
            v.official("v" + version, SHA)


def new_batch(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.13")
    return make_batch(monkeypatch)


def writer_status(api, active):
    for item in (api["actions/runs/5/attempts/1"], v.jobs_for(5, 1)[0]):
        item.update(
            status="in_progress" if active else "completed",
            conclusion=None if active else "success",
        )


def test_preflight(monkeypatch):
    api, r, _ = new_batch(monkeypatch)
    monkeypatch.setenv("GITHUB_REPOSITORY", v.REPO)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")

    def git(cmd, *args):
        if cmd == "rev-parse":
            return "sha1"
        if cmd == "merge-base":
            assert args == ("--is-ancestor", SHA, "HEAD")
            return ""
        return (
            (ROOT / args[0].split(":")[1])
            .read_text("utf8")
            .replace(
                tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"][
                    "version"
                ],
                TAG[1:],
            )
        )

    monkeypatch.setattr(rel, "git", git)
    api["git/ref/tags/" + TAG] = None
    assert rel.preflight(TAG, SHA, 1, 3) == r
    step = v.jobs_for(1, 3)[3]["steps"][0]
    step["conclusion"] = "skipped"
    with pytest.raises(ValueError):
        rel.preflight(TAG, SHA, 1, 3)
    step["conclusion"] = "success"
    api["git/ref/tags/" + TAG] = True
    api["commits/" + TAG]["sha"] = DEF
    with pytest.raises(ValueError):
        rel.preflight(TAG, SHA, 1, 3)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/dev")
    with pytest.raises(ValueError):
        rel.preflight(TAG, SHA, 1, 3)


@pytest.mark.parametrize("public", [False, True])
def test_new_draft(monkeypatch, public):
    api, r, info = new_batch(monkeypatch)
    writer_status(api, True)
    calls = []

    def create(*args):
        if args[0] == "edit":
            assert public and args[2] == "--draft=false"
            r["draft"] = False
            calls.append(args)
            return
        assert args[0] == "create" and "--draft" in args
        assert {Path(p).name for p in args[2 : args.index("--draft")]} == {
            a["name"] for a in r["assets"]
        }
        calls.append(args)
        api["releases?per_page=100&page=1"] = [r]

    monkeypatch.setattr(rel, "gh", create)
    for k, value in dict(
        VALIDATION_RUN="2",
        VALIDATION_ATTEMPT="3",
        GITHUB_RUN_ID="5",
        GITHUB_RUN_ATTEMPT="1",
        GITHUB_SHA=DEF,
    ).items():
        monkeypatch.setenv(k, value)
    rel.publish(TAG, SHA, 1, None, public)
    if public:
        assert [call[0] for call in calls] == ["create", "edit"]
        del api["actions/artifacts/42"]
        with pytest.raises(ValueError):
            v.official(TAG, SHA)
        writer_status(api, False)
        assert v.official(TAG, SHA)[0] == info
        assert v.official(TAG, SHA)[0]["release"]["attempt"] == 3
        return
    assert len(calls) == 1 and rel.find_draft(TAG)["id"] == 78
    api["releases?per_page=100&page=1"].append(r)
    with pytest.raises(ValueError):
        rel.find_draft(TAG)


@pytest.mark.parametrize(
    "fault",
    ["ok", "tag", "draft", "prerelease", "repo", "failed", "missing", "asset", "pr", "target"],
)
def test_public_evidence(batch, fault):
    api, r, info = batch
    r["draft"] = fault == "draft"
    r["prerelease"] = fault == "prerelease"
    if fault == "tag":
        api["commits/" + TAG]["sha"] = DEF
    if fault == "repo":
        api["actions/runs/1"]["repository"]["full_name"] = "wrong"
    if fault == "pr":
        api["actions/runs/1"]["event"] = "push"
    if fault == "failed":
        api["actions/runs/2/attempts/3/jobs?per_page=100"]["jobs"][0]["conclusion"] = "failure"
    if fault == "missing":
        del api["actions/runs/2/attempts/3"]
    if fault == "asset":
        r["assets"][0]["size"] += 1
    if fault == "target":
        api["actions/runs/2/attempts/3/jobs?per_page=100"]["jobs"][0]["name"] = (
            "validate / verify " + DEF
        )
    if fault == "ok":
        assert v.official(TAG, SHA)[0] == info
    else:
        with pytest.raises((ValueError, KeyError)):
            v.official(TAG, SHA)
    with pytest.raises(KeyError):
        v.official("v0.1.10", SHA)


def test_numeric_format():
    for tag in ("v0.1.6", "v0.1.010", "v0.01.12"):
        with pytest.raises(ValueError):
            v.evidence_format(tag, SHA)
    assert v.evidence_format("v0.1.10", SHA) == 1
    assert v.evidence_format("v0.1.100", SHA) == 3


def test_legacy_push(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.10")
    api, r, info = make_batch(monkeypatch)
    r["draft"] = False
    assert info["format"] == 1 and v.canonical(v.official(TAG, SHA)[0]) == api["releases/assets/2"]
    api["actions/runs/1"]["event"] = "pull_request"
    with pytest.raises(ValueError):
        v.official(TAG, SHA)


@pytest.mark.parametrize("fault", ["wrong", "mixed", "empty", "missing", "self"])
def test_reject_bad_new_record(monkeypatch, fault):
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.10")
    api, r, info = make_batch(monkeypatch)
    tag = "v0.1.11"
    info.update(format=2, tag=tag, version=tag[1:])
    info["candidate"] = info.pop("main")
    if fault == "wrong":
        info["format"] = 77
    if fault == "mixed":
        info["main"] = info["candidate"]
    if fault == "empty":
        del info["candidate"]
    if fault == "missing":
        del info["release"]
    r.update(tag_name=tag, draft=False)
    api["commits/" + tag] = {"sha": SHA}
    api["releases/tags/" + tag] = r
    for a in r["assets"]:
        a["name"] = a["name"].replace(TAG[1:], tag[1:])
        if a["name"] == v.EVIDENCE:
            raw = api["releases/assets/2"] = v.canonical(info)
            a.update(size=len(raw), digest="sha256:" + v.digest(raw))
    with pytest.raises(ValueError):
        v.official(tag, SHA)


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "tree",
        "source",
        "base",
        "unrelated",
        "open",
        "changed",
        "queue",
        "regroup",
        "fork",
        "late",
        "reversed",
        "expired",
        "partial",
        "attempt",
        "unknown",
    ],
)
def test_merge_identity(batch, fault):
    api, record, info = batch
    plan = info["candidate"]["plan"]
    commit = api["commits/" + SHA]
    pr = api["pulls/7"]
    jobs = api["actions/runs/1/attempts/3/jobs?per_page=100"]
    if fault == "fork":
        pr["head"]["repo"]["full_name"] = "other/fork"
    if fault == "late":
        jobs["jobs"][0]["completed_at"] = "2026-01-03T00:00:00Z"
    if fault == "reversed":
        commit["parents"].reverse()
    if fault == "tree":
        commit["commit"]["tree"]["sha"] = DEF
    if fault == "source":
        commit["parents"][1]["sha"] = DEF
    if fault == "base":
        commit["parents"][0]["sha"] = DEF
    if fault == "unrelated":
        pr["merge_commit_sha"] = DEF
    if fault == "open":
        pr["merged"] = False
    if fault == "changed":
        plan["inputs"]["build"] = "other"
    if fault == "unknown":
        api["actions/runs/1"]["path"] = "other"
    if fault in ("queue", "regroup"):
        plan.update(event="merge_group", pr=None)
        api["actions/runs/1"].update(event="merge_group", head_sha=plan["head"])
        api[f"commits/{SHA}/pulls"] = [pr]
        set_jobs(api, plan)
        if fault == "regroup":
            api["actions/runs/1"]["head_sha"] = DEF
    if fault == "expired":
        api["actions/runs/1/artifacts?name=candidate-3"]["artifacts"][0]["expired"] = True
        with pytest.raises(ValueError):
            v.verify_candidate(1, SHA)
        record["draft"] = False
        assert v.official(TAG, SHA)[0] == info
        return
    if fault == "attempt":
        jobs["jobs"][0]["run_attempt"] = 2
    if fault == "partial":
        jobs["jobs"].pop()
        jobs["total_count"] -= 1
    if fault in ("ok", "queue"):
        api["actions/runs/1/attempts/3/jobs?per_page=100&page=2"] = dict(
            total_count=4, jobs=jobs["jobs"][2:]
        )
        jobs["jobs"] = jobs["jobs"][:2]
        assert v.verify_candidate(1, SHA, plan)["job_id"] == 41
    else:
        with pytest.raises(ValueError):
            v.verify_candidate(1, SHA, plan)


def test_fourth_layer_required(batch):
    api, record, info = batch
    record["draft"] = False
    api["actions/runs/2/attempts/3/jobs?per_page=100"]["jobs"][-1]["conclusion"] = "skipped"
    with pytest.raises(ValueError):
        v.official(TAG, SHA)


@pytest.mark.parametrize("tag", ["v0.1.14", "v0.1.15"])
def test_merged_git_tree(tmp_path, monkeypatch, tag):
    import subprocess

    import ci_policy

    monkeypatch.setattr(sys.modules[__name__], "TAG", tag)
    monkeypatch.setattr(ci_policy, "CHECKOUT", tmp_path)

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=a@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-q")
    draft = f"> 候选版 {TAG}\n\n## {TAG} 发行记录\n待确认\n## Usage\ninstall"
    (tmp_path / "MANUAL.md").write_text(draft, encoding="utf8")
    git("add", "MANUAL.md")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / "uv.lock").write_text("fixture")
    git("add", "uv.lock")
    git("commit", "-qm", "source")
    src = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")

    def merge(msg):
        return git("commit-tree", tree, "-p", base, "-p", src, "-m", msg)

    head, target = merge("candidate"), merge("merged")
    git("checkout", "-q", head)
    data = {
        "number": 3,
        "pull_request": {
            "base": {"sha": base, "ref": "main"},
            "head": {"sha": src, "ref": "dev", "repo": {"full_name": v.REPO}},
        },
    }
    plan = ci_policy.candidate_plan(
        ci_policy.plan("pull_request", data, "refs/pull/3/merge", head), data
    )
    assert head != target
    # Run the actual pre-script producer against a local two-parent checkout.
    steps = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))["jobs"]["plan"][
        "steps"
    ]
    step = next(s for s in steps if s.get("name") == "Record third-layer candidate")
    env = dict(
        os.environ,
        RUNNER_TEMP=str(tmp_path),
        GITHUB_REPOSITORY=v.REPO,
        HEAD_REPO=v.REPO,
        GITHUB_HEAD_REF="dev",
        BASE_SHA=base,
        HEAD_SHA=src,
        GITHUB_SHA=head,
        PR_NUMBER="3",
        GITHUB_RUN_ID="1",
        GITHUB_RUN_ATTEMPT="3",
    )
    cmd = ["pwsh", "-NoProfile", "-Command", step["run"]]
    subprocess.run(cmd, cwd=tmp_path, env=env, check=True)
    path = tmp_path / "candidate.json"
    original = json.loads(path.read_bytes())
    path.unlink()
    bad = subprocess.run(cmd, cwd=tmp_path, env=dict(env, HEAD_SHA=head), capture_output=True)
    assert bad.returncode and not path.exists()
    api = {
        "pulls/3": dict(data["pull_request"], merged=True, number=3, merge_commit_sha=target),
        "commits/" + target: dict(
            sha=target,
            parents=[dict(sha=x) for x in git("show", "-s", "--format=%P", target).split()],
            commit=dict(tree=dict(sha=git("rev-parse", target + "^{tree}"))),
        ),
    }
    monkeypatch.setattr(v, "request", api.__getitem__)
    v.verify_merge(plan, target)
    api["git/ref/heads/main"] = {"object": {"sha": DEF}}
    v.verify_merge(plan, target)  # Later branch movement cannot invalidate a historical merge.
    # Read one merged candidate through the public release, manual and all maintenance gates.
    import check_manual
    import maintenance

    monkeypatch.setattr(sys.modules[__name__], "SHA", target)
    records, public, info = make_batch(monkeypatch, plan)
    assert info["candidate"]["original"]["record"] == original
    public["draft"] = False
    git("tag", TAG, target)
    git("checkout", "-q", src)
    (tmp_path / "MANUAL.md").write_text(draft.replace("待确认", "已核对"), encoding="utf8")
    monkeypatch.setenv("BASELINE", src)
    git("add", "MANUAL.md")
    git("commit", "-qm", "backfill")
    monkeypatch.setattr(check_manual, "ROOT", tmp_path)
    url = "https://github.com/" + v.REPO
    attachments = list(info["packages"])
    if v.installer_required(TAG):
        attachments.append(info["installer"])
    section = " ".join(
        [
            f"{url}/releases/tag/{TAG}",
            public["published_at"],
            target,
            "Windows Linux Host 本地 CI 业务 安装 回滚",
            *[
                f"{url}/actions/runs/{j['run_id']}/job/{j['job_id']}"
                for j in v.verification_jobs(info)
            ],
            *[f"{p['name']} | {p['size']} | {p['sha256']}" for p in attachments],
        ]
    )
    old = rerun(records, 1)
    release_attempt = rerun(records, 2)
    check_manual.published(section, TAG, target)
    if v.installer_required(TAG):
        with pytest.raises(ValueError, match="发行包"):
            check_manual.published(section.replace(v.installer_name(TAG), "missing"), TAG, target)
    files = tmp_path / "downloads"
    files.mkdir()
    pins = tmp_path / "record.json"
    for asset in public["assets"]:
        (files / asset["name"]).write_bytes(records[f"releases/assets/{asset['id']}"])
    monkeypatch.setenv("REPLICATOR_RELEASE_RECORD", str(pins))
    monkeypatch.setenv("REPLICATOR_RELEASE_FILES", str(files))
    monkeypatch.setattr(maintenance, "ROOT", tmp_path / "tools")
    monkeypatch.setattr(maintenance, "git", lambda *args: maintenance.KNOWN["0.1.10"])
    monkeypatch.setattr(
        maintenance, "project_version", lambda root, sha: TAG[1:] if sha == target else "0.1.10"
    )
    monkeypatch.setattr(maintenance, "verify_tag", lambda *args: None)

    def stop_before_writes(root, sha):
        assert sha == target
        raise maintenance.Stop("verified")

    monkeypatch.setattr(maintenance, "check_lock", stop_before_writes)
    for failed in (None, release_attempt, old):
        if failed:
            records[failed]["conclusion"] = "failure"
            with pytest.raises(ValueError):
                check_manual.published(section, TAG, target)
            pins.unlink(missing_ok=True)
        else:
            pins.write_bytes(v.export_record(TAG, target))
        error = "请核对正式发布" if failed else "verified"
        for mode in (None, False, True):
            options = dict(
                tag=TAG,
                commit=target,
                overwrite=mode,
                backup=str(tmp_path / "backup"),
                workspaces=[],
                states=[],
            )
            entry = maintenance.install if mode is None else maintenance.prepare_upgrade
            with pytest.raises(maintenance.Stop, match=error):
                entry(tmp_path / "project", options, {})
        if failed:
            records[failed]["conclusion"] = "success"
        assert not (tmp_path / "project").exists() and not (tmp_path / "backup").exists()
    monkeypatch.setattr(v, "request", api.__getitem__)
    plan["inputs"]["uv"] = "other"
    with pytest.raises(ValueError):
        v.verify_merge(plan, target)


@pytest.mark.parametrize(
    "fault", ["branch", "version", "published", "push", "event", "repo", "old", "ancestor"]
)
def test_preflight_rejects(monkeypatch, fault):
    api, record, _ = new_batch(monkeypatch)
    for key, val in {
        "GITHUB_REPOSITORY": v.REPO,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
    }.items():
        monkeypatch.setenv(key, val)

    def git(cmd, *args):
        if cmd == "rev-parse":
            return "sha1"
        if cmd == "merge-base":
            if fault == "ancestor":
                raise ValueError("unrelated")
            return ""
        raw = (
            (ROOT / args[0].split(":")[1])
            .read_text("utf8")
            .replace(
                tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"][
                    "version"
                ],
                TAG[1:],
            )
        )
        return raw.replace(TAG[1:], "0.0.1") if fault == "version" else raw

    monkeypatch.setattr(rel, "git", git)
    api["git/ref/tags/" + TAG] = None
    if fault == "branch":
        monkeypatch.setenv("GITHUB_REF", "refs/heads/dev")
    if fault == "repo":
        monkeypatch.setenv("GITHUB_REPOSITORY", "elsewhere")
    if fault == "published":
        record["draft"] = False
    if fault == "push":
        api["actions/runs/1"]["event"] = "push"
    if fault == "event":
        monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    with pytest.raises(ValueError):
        rel.preflight("v0.1.10" if fault == "old" else TAG, SHA, 1, 3)


def test_resume_identity(batch, monkeypatch):
    api, record, _ = batch
    monkeypatch.setattr(rel, "gh", lambda *a: pytest.fail("must not write"))
    with pytest.raises(ValueError):
        rel.publish(TAG, SHA, 2, record, True)
    api["actions/artifacts/42"]["name"] = "packages-4"
    with pytest.raises(ValueError):
        rel.publish(TAG, SHA, 1, record, True)
    monkeypatch.setattr(rel, "preflight", lambda *a: None)
    monkeypatch.setattr(rel, "find_draft", lambda tag: record)
    for k, value in dict(
        ACTION="resume", PHASE="publish", CANDIDATE_RUN="1", TAG=TAG, TARGET=SHA, DRAFT_ID="99"
    ).items():
        monkeypatch.setenv(k, value)
    with pytest.raises(ValueError):
        rel.main()


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "attempt",
        "expired",
        "bytes",
        "late",
        "tree",
        "wrong_run",
        "failed",
        "wrong_candidate",
        "mixed",
        "absent",
    ],
)
def test_cross_run_reuse(monkeypatch, fault):
    api, record, info = new_batch(monkeypatch)
    monkeypatch.setattr(rel, "gh", lambda *a: pytest.fail("unexpected write"))
    if fault == "ok":
        rerun(api, 2)
        rel.publish(TAG, SHA, 1, record, False)
        assert info["publication"] == {"run_id": 5, "attempt": 1}
        assert "release-quality" in info["release"]["jobs"]
        return
    if fault == "expired":
        api["actions/artifacts/42"]["expired"] = True
    if fault == "bytes":
        files = v.frozen(TAG, 42, 2, 3)
        changed = io.BytesIO()
        with zipfile.ZipFile(changed, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, b"other" if name.endswith(".whl") else data)
        api["actions/artifacts/42/zip"] = changed.getvalue()
    if fault == "late":
        v.jobs_for(1, 3)[0]["completed_at"] = "2026-01-03T00:00:00Z"
    if fault == "tree":
        api["commits/" + SHA]["commit"]["tree"]["sha"] = DEF
    if fault == "wrong_run":
        api["actions/artifacts/42"]["workflow_run"]["id"] = 5
    if fault == "attempt":
        api["actions/artifacts/42"]["name"] = "packages-4"
    if fault == "wrong_candidate":
        monkeypatch.setenv("CANDIDATE_ATTEMPT", "4")
    if fault == "failed":
        api["actions/runs/2/attempts/3"]["conclusion"] = "failure"
    if fault == "absent":
        del api["actions/artifacts/42"]
    if fault == "mixed":
        info["format"] = 2
        raw = api["releases/assets/2"] = v.canonical(info)
        record["assets"][2].update(size=len(raw), digest="sha256:" + v.digest(raw))
    with pytest.raises((ValueError, KeyError)):
        rel.publish(TAG, SHA, 1, record, True)


@pytest.mark.parametrize(
    "action,validation,draft,valid",
    [
        ("validate", "", "", True),
        ("validate", "2", "", False),
        ("draft", "2", "", True),
        ("publish", "", "", False),
        ("resume", "", "78", True),
        ("resume", "2", "78", False),
        ("other", "", "", False),
    ],
)
def test_action_inputs(monkeypatch, action, validation, draft, valid):
    calls = []
    for key, value in dict(
        ACTION=action,
        VALIDATION_RUN=validation,
        VALIDATION_ATTEMPT="3" if validation else "",
        DRAFT_ID=draft,
        CANDIDATE_RUN="1",
        CANDIDATE_ATTEMPT="3",
        TAG=TAG,
        TARGET=SHA,
        PHASE="plan",
    ).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(rel, "preflight", lambda *a: calls.append(a))
    monkeypatch.setattr(rel, "publish", lambda *a: pytest.fail("unexpected publication"))
    if valid:
        rel.main()
        assert len(calls) == 1
    else:
        with pytest.raises(ValueError):
            rel.main()
        assert not calls


@pytest.mark.parametrize("size", [40, 64])
def test_object_format(size):
    assert v.oid("a" * size, size)
    for bad in ["a" * 12, "0" * size, "A" * size, "a" * (104 - size)]:
        assert not v.oid(bad, size)
    assert not v.oid("b" * 48, 48)


@pytest.mark.parametrize(
    "fault", ["wrong_target", "wrong_candidate", "failed", "empty", "expired", "attempt", "quality"]
)
def test_first_write_requires_frozen_validation(monkeypatch, fault):
    api, _, _ = new_batch(monkeypatch)
    writer_status(api, True)
    for key, value in dict(
        VALIDATION_RUN="2", VALIDATION_ATTEMPT="3", GITHUB_RUN_ID="5", GITHUB_RUN_ATTEMPT="1"
    ).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(rel, "gh", lambda *a: pytest.fail("must not publish"))
    jobs = api["actions/runs/2/attempts/3/jobs?per_page=100"]["jobs"]
    if fault == "wrong_target":
        jobs[0]["name"] = jobs[0]["name"].replace(SHA, DEF)
    if fault == "wrong_candidate":
        jobs[0]["name"] = jobs[0]["name"].replace(" 1-3 ", " 1-4 ")
    if fault == "empty":
        del api["actions/artifacts/42/zip"]
    if fault == "expired":
        api["actions/artifacts/42"]["expired"] = True
    if fault == "failed":
        api["actions/runs/2"]["conclusion"] = "failure"
    if fault == "attempt":
        monkeypatch.setenv("VALIDATION_ATTEMPT", "1")
    if fault == "quality":
        next(j for j in jobs if j["name"] == "release-quality")["conclusion"] = "failure"
    with pytest.raises((ValueError, KeyError)):
        rel.publish(TAG, SHA, 1, None, True)


@pytest.mark.parametrize("tag", ["v0.1.13", "v0.1.15", "v0.1.16"])
def test_validate_draft_resume_offline(monkeypatch, tag, signing_identity):
    signed = v.signed_record_required(tag)
    if signed:
        from cryptography.hazmat.primitives import serialization as ser

        monkeypatch.setenv(
            "EIR_RELEASE_MODULUS", format(signing_identity.public_key().public_numbers().n, "x")
        )
    monkeypatch.setattr(sys.modules[__name__], "TAG", tag)
    api, record, info = make_batch(monkeypatch)
    for key, value in dict(
        TAG=TAG,
        TARGET=SHA,
        CANDIDATE_RUN="1",
        ACTION="validate",
        PHASE="plan",
        GITHUB_REPOSITORY=v.REPO,
        GITHUB_REF="refs/heads/main",
        GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_RUN_ID="5",
        GITHUB_RUN_ATTEMPT="1",
        DRAFT_ID="",
        VALIDATION_RUN="",
        VALIDATION_ATTEMPT="",
    ).items():
        monkeypatch.setenv(key, value)

    def git(cmd, *args):
        if cmd == "rev-parse":
            return "sha1"
        if cmd == "merge-base":
            return ""
        if args[0].endswith("uv.lock"):
            return f'[[package]]\nname="{v.PACKAGE}"\nversion="{TAG[1:]}"'
        return f'[project]\nname="{v.PACKAGE}"\nversion="{TAG[1:]}"'

    monkeypatch.setattr(rel, "git", git)
    api["git/ref/tags/" + TAG] = None
    api["releases/tags/" + TAG] = None
    api["releases?per_page=100&page=1"] = []
    writes = []

    def gh(operation, *args):
        writes.append(operation)
        if operation == "create":
            assets = {Path(p).name: Path(p).read_bytes() for p in args[1 : args.index("--draft")]}
            assert assets.pop(v.EVIDENCE) == v.canonical(info)
            assert assets == v.frozen(TAG, 42, 2, 3)
            api["releases?per_page=100&page=1"] = [record]
        elif operation == "upload":
            assert signed and not record["draft"]
            attach_seal(api, record, args[1])
        else:
            record["draft"] = False
            api["releases/tags/" + TAG] = record

    monkeypatch.setattr(rel, "gh", gh)
    rel.main()
    assert writes == []
    for action, run, attempt, draft in [("draft", "2", "3", ""), ("resume", "", "", "78")]:
        for k, val in dict(
            ACTION=action,
            VALIDATION_RUN=run,
            VALIDATION_ATTEMPT=attempt,
            DRAFT_ID=draft,
            PHASE="publish",
            GITHUB_RUN_ID="5" if not draft else "6",
        ).items():
            monkeypatch.setenv(k, val)
        writer_status(api, not draft)
        if signed and draft:
            pem = signing_identity.private_bytes(
                ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()
            )
            monkeypatch.setenv("EIR_RELEASE_SIGNING_KEY", pem.decode())
        rel.main()
    assert writes == (["create", "edit", "upload"] if signed else ["create", "edit"])
    api["actions/artifacts/42"]["expired"] = True
    assert v.official(TAG, SHA)[0] == info


@pytest.mark.parametrize(
    "run,index,step",
    [
        (1, 2, 0),
        (1, 3, 1),
        (2, 0, 0),
        (2, 1, 0),
        (2, 2, 0),
        (2, 4, 2),
        (2, 3, 0),
        (2, 4, 0),
        (2, 5, 1),
        (2, 6, 0),
    ],
)
@pytest.mark.parametrize("fault", ["missing", "duplicate", "skipped", "failure", "cancelled"])
def test_required_steps(monkeypatch, run, index, step, fault):
    api, record, _ = new_batch(monkeypatch)
    monkeypatch.setattr(rel, "gh", lambda *args: pytest.fail("unexpected write"))
    monkeypatch.setenv("VALIDATION_RUN", "2")
    monkeypatch.setenv("VALIDATION_ATTEMPT", "3")
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    steps = v.jobs_for(run, 3)[index]["steps"]
    if fault == "missing":
        steps.pop(step)
    elif fault == "duplicate":
        steps.append(steps[step])
    else:
        steps[step]["conclusion"] = fault
    for draft in (None, record):
        writer_status(api, draft is None)
        with pytest.raises(ValueError):
            rel.publish(TAG, SHA, 1, draft, True)
    record["draft"] = False
    with pytest.raises(ValueError):
        v.official(TAG, SHA)


def test_docs_steps(batch):
    api, _, info = batch
    plan = dict(info["candidate"]["plan"], scope="docs")
    set_jobs(api, plan)
    assert v.verify_candidate(1, SHA, plan)["plan"] == plan


@pytest.mark.parametrize("branch", ["dev", "main"])
def test_original_pr_branch(monkeypatch, branch):
    api, record, info = new_batch(monkeypatch)
    plan = dict(info["candidate"]["plan"], branch=branch)
    set_jobs(api, plan)
    pr = api["pulls/7"]
    pr["base"]["ref"] = branch
    source = pr["head"]["ref"] = "dev" if branch == "main" else "feature/sync"
    run = api["actions/runs/1"]
    api["git/ref/heads/" + source] = {"object": {"sha": DEF}}
    run.pop("head_branch")
    for wrong in (None, "feature/other"):
        if wrong:
            run["head_branch"] = wrong
        with pytest.raises(ValueError):
            v.verify_candidate(1, SHA, plan, branch)
        if branch == "main":
            with pytest.raises(ValueError):
                v.verify_assets(record, TAG, SHA, True)
    run["head_branch"] = source
    assert v.verify_candidate(1, SHA, plan, branch)["plan"] == plan


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "repository",
        "path",
        "event",
        "branch",
        "attempt",
        "job",
        "version",
        "target",
        "validation",
        "validation_attempt",
        "failed",
        "rerun",
        "active",
        "wrong_job_attempt",
    ],
)
def test_first_publication_origin(monkeypatch, fault):
    api, record, info = new_batch(monkeypatch)
    monkeypatch.setattr(rel, "gh", lambda *args: pytest.fail("unexpected write"))
    run = api["actions/runs/5/attempts/1"]
    job = v.jobs_for(5, 1)[0]
    if fault == "missing":
        info["publication"] = dict(run_id=999999, attempt=44)
        raw = api["releases/assets/2"] = v.canonical(info)
        record["assets"][2].update(size=len(raw), digest="sha256:" + v.digest(raw))
    elif fault == "repository":
        run["repository"] = dict(full_name="other/repo")
    elif fault == "path":
        run["path"] = ".github/workflows/ci.yml"
    elif fault == "event":
        run["event"] = "push"
    elif fault == "branch":
        run["head_branch"] = "dev"
    elif fault == "attempt":
        run["run_attempt"] = 2
    elif fault == "wrong_job_attempt":
        job["run_attempt"] = 2
    elif fault == "failed":
        job["conclusion"] = "failure"
    elif fault == "rerun":
        api["actions/runs/5"] = dict(run, run_attempt=2)
        run["conclusion"] = "failure"
    elif fault == "active":
        writer_status(api, True)
        for writer in [(6, 1, DEF), (5, 2, DEF), (5, 1, SHA)]:
            with pytest.raises(ValueError):
                v.verify_assets(record, TAG, SHA, True, writer=writer)
    else:
        old, new = {
            "job": ("publish", "resume"),
            "version": (TAG, "v0.1.14"),
            "target": (SHA, DEF),
            "validation": ("2-3", "7-3"),
            "validation_attempt": ("2-3", "2-4"),
        }[fault]
        job["name"] = job["name"].replace(old, new)
    with pytest.raises((ValueError, KeyError)):
        rel.publish(TAG, SHA, 1, record, True)
    record["draft"] = False
    with pytest.raises((ValueError, KeyError)):
        v.official(TAG, SHA)


def test_export_only_verified_publication(monkeypatch):
    api, record, info = new_batch(monkeypatch)
    with pytest.raises(ValueError):
        v.export_record(TAG, SHA)
    record.update(draft=False, prerelease=True)
    with pytest.raises(ValueError):
        v.export_record(TAG, SHA)
    record.update(prerelease=False)
    writer_status(api, True)
    with pytest.raises(ValueError):
        v.export_record(TAG, SHA)
    writer_status(api, False)
    pins = v.export_record(TAG, SHA)
    assert pins == v.canonical(
        v.member_record(
            info, record["published_at"], v.digest(b"entry"), v.managed(v.frozen(TAG, 42, 2, 3))
        )
    )
    assert v.digest(api["releases/assets/2"]).encode() in pins
    rerun(api, 2)
    assert v.export_record(TAG, SHA) == pins


def test_offline_record(monkeypatch, tmp_path):
    api, record, info = new_batch(monkeypatch)
    record["draft"] = False
    pins = tmp_path / "trusted.json"
    pins.write_bytes(v.export_record(TAG, SHA))
    folder = tmp_path / "assets"
    folder.mkdir()
    for a in record["assets"]:
        (folder / a["name"]).write_bytes(api[f"releases/assets/{a['id']}"])
    monkeypatch.setattr(v, "request", lambda *args: pytest.fail("network"))
    assert v.verify_local(TAG, SHA, pins, folder) == info
    for tag, sha in [(TAG, DEF), ("v0.1.14", SHA)]:
        with pytest.raises(ValueError):
            v.verify_local(tag, sha, pins, folder)
    fake = folder / "record.json"
    fake.write_bytes(pins.read_bytes())
    with pytest.raises(ValueError):
        v.verify_local(TAG, SHA, fake, folder)
    (folder / v.EVIDENCE).write_bytes(b"{}")
    with pytest.raises(ValueError):
        v.verify_local(TAG, SHA, pins, folder)


@pytest.mark.parametrize("tag", ["v0.1.12", "v0.1.13", "v0.2.0"])
def test_exact_windows_boundary(tag):
    prefix = v.PACKAGE.replace("-", "_") + "-" + tag[1:]
    files = {prefix + ".tar.gz": b"s", prefix + "-py3-none-any.whl": b"w"}
    if tag != "v0.1.12":
        with pytest.raises(ValueError):
            v.packages(tag, files)
        files[v.windows_name(tag)] = b"z"
    assert len(v.packages(tag, files)) == len(files)
    with pytest.raises(ValueError):
        v.packages(tag, files | {"other.zip": b"x"})


def test_windows_cli_dispatch(tmp_path, monkeypatch):
    import runpy

    cli = runpy.run_path(str(ROOT / "tests/upgrade_roundtrip.py"))["main"]
    scope = cli.__globals__
    seen = []
    monkeypatch.setitem(scope, "TARGETS", dict(reversed(scope["TARGETS"].items())))
    monkeypatch.setitem(scope, "windows_matrix", lambda args, *_: seen.append(args.baseline))
    monkeypatch.setenv("CHECK_REPORTS", str(tmp_path))
    (ROOT / ".cache").mkdir(exist_ok=True)
    workflow = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text("utf8"))
    loop = workflow["jobs"]["install"]["steps"][-1]["run"].splitlines()[0]
    starts = [s.strip(" '") for s in loop.split(" in ")[1].split(")")[0].split(",")]
    assert tuple(starts) == scope["WINDOWS_BASELINES"]
    for version in [*starts, "v0.1.1"]:
        monkeypatch.setattr(
            sys, "argv", ["probe", "--baseline", version, "--candidate", SHA, "--dist", "dist"]
        )
        if version == "v0.1.1":
            with pytest.raises(SystemExit) as exc:
                cli()
            assert exc.value.code == 2
        else:
            cli()
    assert seen == [
        "v0.1.15",
        "package-v0.1.15",
        "v0.1.14",
        "package-v0.1.14",
        "v0.1.13",
        "v0.1.12",
        "v0.1.7",
        "v0.1.8",
        "v0.1.9",
        "v0.1.10",
        "v0.1.11",
        "package",
    ]
    assert scope["TARGETS"]["v0.1.14"] == "23db390215679d615adb6685834c6b4dad9ace51"
    assert scope["TARGETS"]["v0.1.13"] == "2596b76605d7dc190064d36a86ef45c2e7e96127"


def test_windows_freeze_and_migration():
    jobs = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text("utf8"))["jobs"]
    assert jobs["build"]["runs-on"] == "windows-latest"
    frozen = jobs["build"]["steps"][-1]["with"]["path"].split()
    assert "dist/*.zip" in frozen and "dist/*.exe" in frozen
    assert 'installer.ps1" -Stage build' in (ROOT / "scripts/ci/release.ps1").read_text("utf8")
    probe = (ROOT / ".github/workflows/ci.yml").read_text("utf8")
    assert "installer.ps1 -Stage probe" in probe
    runtime = jobs["install"]["steps"][-2]
    assert (
        runtime["if"] == "runner.os == 'Windows'"
        and "installer.ps1 -Stage runtime" in runtime["run"]
    )
    steps = jobs["install"]["steps"]
    assert steps[-1]["name"] == "Verify historical upgrades and rollbacks"
    assert "--dist dist" in steps[-1]["run"]
    assert steps[-1]["run"].index("v0.1.12") < steps[-1]["run"].index("v0.1.7")
    assert "'package'" in steps[-1]["run"]


def test_frozen_duplicate_windows_member(monkeypatch):
    api, _, _ = new_batch(monkeypatch)
    files = v.frozen(TAG, 42, 2, 3)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        with pytest.warns(UserWarning):
            z.writestr(v.windows_name(TAG), b"x")
    api["actions/artifacts/42/zip"] = out.getvalue()
    with pytest.raises(ValueError):
        v.frozen(TAG, 42, 2, 3)


@pytest.mark.parametrize("attempt", ["none", "api.github.com", "example.invalid"])
def test_monitored_child(tmp_path, attempt):
    import os
    import runpy
    import subprocess

    cli = runpy.run_path(str(ROOT / "tests/upgrade_roundtrip.py"))
    env = dict(os.environ, UV_CACHE_DIR=str(tmp_path))
    env.pop("UV_OFFLINE", None)
    original = env.copy()
    report = {"observations": {}, "proxy_attempts": {"github": 0, "other": 0}}
    probe = """
import os,sys,http.client
from urllib.parse import urlsplit
assert os.environ['UV_OFFLINE']=='1'
assert os.environ['REPLICATOR_OFFLINE_CACHE']==os.environ['UV_CACHE_DIR']
u=urlsplit(os.environ['HTTPS_PROXY'])
assert u.hostname=='127.0.0.1'
if sys.argv[1]!='none':
    c=http.client.HTTPConnection('127.0.0.1',u.port,timeout=3)
    c.request('CONNECT',sys.argv[1]+':443')
    assert c.getresponse().status==429
"""

    def run(command):
        subprocess.run(command, env=env, check=True, timeout=10)

    command = [sys.executable, "-I", "-B", "-c", probe, attempt]
    if attempt == "none":
        for mode in ("default", "overwrite"):
            for op in ("install", "upgrade", "diagnose", "rollback", "uninstall"):
                cli["offline_entry"](run, command, env, report, mode, op)
        assert len(report["observations"]) == 10
    else:
        with pytest.raises(AssertionError):
            cli["offline_entry"](run, command, env, report, "default", "install")
        assert report["proxy_attempts"]["github" if attempt == "api.github.com" else "other"] == 1
    assert env == original


@pytest.mark.parametrize(
    "field", ["head", "candidate", "tree", "base", "pr", "run", "repository", "attempt", "schema"]
)
def test_original_identity(batch, field):
    api, _, info = batch
    plan = info["candidate"]["plan"]
    install_original(api, plan, **{field: plan["head"] if field == "head" else plan["sources"][0]})
    with pytest.raises(ValueError):
        v.verify_candidate(1, SHA)


@pytest.mark.parametrize(
    "fault",
    [
        "expired",
        "digest",
        "duplicate",
        "missing",
        "run",
        "wrong_attempt",
        "missing_step",
        "step_order",
        "source_tree",
        "run_before_pr",
        "quality_before_run",
        "pr_base",
        "fork",
        "source_sha",
        "extra_page",
        "empty_page",
    ],
)
def test_original_gate(batch, fault):
    api, _, info = batch
    plan = info["candidate"]["plan"]
    item = api[artifact_list]["artifacts"][0]
    jobs = v.jobs_for(1, 3)
    if fault == "expired":
        item["expired"] = True
    if fault == "digest":
        item["digest"] = "sha256:" + "0" * 64
    if fault == "duplicate":
        api[artifact_list] = dict(total_count=2, artifacts=[item, dict(item, id=13)])
    if fault == "missing":
        api[artifact_list] = dict(total_count=0, artifacts=[])
    if fault == "run":
        item["workflow_run"]["id"] = 2
    if fault == "wrong_attempt":
        rerun(api, 1)
    if fault == "missing_step":
        jobs[1]["steps"][1]["conclusion"] = "skipped"
    if fault == "step_order":
        jobs[1]["steps"][1]["number"] = 1
    if fault == "source_tree":
        api["commits/" + plan["sources"][0]]["commit"]["tree"]["sha"] = DEF
    if fault == "run_before_pr":
        api["pulls/7"]["created_at"] = "2026-01-01T00:00:00Z"
    if fault == "quality_before_run":
        jobs[0]["completed_at"] = "2025-12-30T12:00:00Z"
    if fault == "pr_base":
        api["pulls/7"]["base"]["sha"] = DEF
    if fault == "fork":
        api["actions/runs/1"]["head_repository"]["full_name"] = "other/repo"
    if fault == "source_sha":
        api["actions/runs/1"]["head_sha"] = plan["head"]
        for job in jobs:
            job["head_sha"] = plan["head"]
    if fault in ("extra_page", "empty_page"):
        api[artifact_list]["total_count"] = 2
        api[artifact_list + "&page=2"] = dict(
            total_count=2, artifacts=[] if fault == "empty_page" else [dict(item, id=14)]
        )
    with pytest.raises(ValueError):
        v.verify_candidate(1, SHA, attempt=3)


def test_original_paginated_and_historical(batch):
    api, record, info = batch
    run = api["actions/runs/1"]
    run.update(display_title="changed", pull_requests=[{"number": 99}, {"number": 88}])
    api[artifact_list + "&page=2"] = dict(api[artifact_list], total_count=2)
    api[artifact_list] = dict(total_count=2, artifacts=[dict(id=91, name="unrelated")])
    assert v.verify_candidate(1, SHA) == info["candidate"]
    assert info["candidate"]["original"]["id"] == 12
    del api[artifact_list], api["actions/artifacts/12/zip"]
    record["draft"] = False
    assert v.official(TAG, SHA)[0] == info


@pytest.mark.parametrize(
    "quality,old,valid",
    [
        ("1", "", True),
        ("", "1", True),
        ("1", "1", True),
        ("1", "2", False),
        ("", "", False),
        ("0", "", False),
    ],
)
def test_candidate_alias(monkeypatch, quality, old, valid):
    calls = []
    for k, val in dict(
        ACTION="validate",
        PHASE="plan",
        QUALITY_RUN_ID=quality,
        CANDIDATE_RUN=old,
        CANDIDATE_ATTEMPT="3",
        TARGET=SHA,
        TAG=TAG,
    ).items():
        monkeypatch.setenv(k, val)
    monkeypatch.setattr(rel, "preflight", lambda *args: calls.append(args))
    if valid:
        rel.main()
        assert calls == [(TAG, SHA, "1", 3)]
    else:
        with pytest.raises(ValueError):
            rel.main()
        assert not calls


def test_format_three_before_originals(monkeypatch):
    api, record, info = new_batch(monkeypatch)
    del info["candidate"]["original"]
    del api[artifact_list], api["actions/artifacts/12/zip"]
    v.jobs_for(1, 3)[1].pop("steps")
    api["actions/runs/1"].pop("head_repository")
    raw = api["releases/assets/2"] = v.canonical(info)
    record["assets"][2].update(size=len(raw), digest="sha256:" + v.digest(raw))
    record["draft"] = False
    assert v.official("v0.1.13", SHA)[0] == info


def test_no_downgrade_for_future_release(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.14")
    api, record, info = make_batch(monkeypatch)
    record["draft"] = False
    assert v.official(TAG, SHA)[0] == info
    del info["candidate"]["original"]
    raw = api["releases/assets/2"] = v.canonical(info)
    record["assets"][2].update(size=len(raw), digest="sha256:" + v.digest(raw))
    with pytest.raises(ValueError):
        v.official(TAG, SHA)


@pytest.mark.parametrize("fault", ["none", "wrong_tree", "wrong_order", "missing_member"])
def test_queue_evidence_uses_all_members(batch, fault):
    api, _, info = batch
    plan = dict(info["candidate"]["plan"], event="merge_group", pr=None)
    last = plan["sources"][0]
    mid = "9" * 40
    plan["sources"] = [DEF, last]
    api["actions/runs/1"].update(event="merge_group", head_sha=plan["head"])
    set_jobs(api, plan)
    api["commits/" + SHA]["parents"][0]["sha"] = mid
    api["commits/" + mid] = dict(sha=mid, parents=[dict(sha=plan["base"]), dict(sha=DEF)])
    pr = api["pulls/7"]
    api[f"commits/{SHA}/pulls"] = [dict(pr, base=dict(pr["base"], sha=mid))]
    api[f"commits/{mid}/pulls"] = [
        dict(pr, number=6, merge_commit_sha=mid, head=dict(pr["head"], sha=DEF))
    ]
    if fault == "wrong_tree":
        api["commits/" + last]["commit"]["tree"]["sha"] = DEF
    if fault == "wrong_order":
        api["commits/" + mid]["parents"].reverse()
    if fault == "missing_member":
        api[f"commits/{mid}/pulls"] = []
    if fault == "none":
        assert v.verify_candidate(1, SHA, plan)["plan"] == plan
    else:
        with pytest.raises(ValueError):
            v.verify_candidate(1, SHA, plan)


@pytest.mark.parametrize("fault", ["missing", "extra", "bytes", "metadata", "legacy"])
def test_installer_bound_to_frozen_release(monkeypatch, tmp_path, fault):
    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.15")
    api, record, info = make_batch(monkeypatch)
    record["draft"] = False
    files = v.frozen(TAG, 42, 2, 3)
    entry = v.installer_name(TAG)
    assert len(info["packages"]) == 3 and info["installer"]["name"] == entry
    folder = tmp_path / "files"
    folder.mkdir()
    pins = tmp_path / "release.json"
    pins.write_bytes(v.export_record(TAG, SHA))
    for asset in record["assets"]:
        if asset["name"] != entry:
            (folder / asset["name"]).write_bytes(api[f"releases/assets/{asset['id']}"])
    assert v.verify_local(TAG, SHA, pins, folder) == info
    if fault == "missing":
        record["assets"] = [a for a in record["assets"] if a["name"] != entry]
        del files[entry]
        with pytest.raises(ValueError):
            v.manifest(TAG, files)
    elif fault == "extra":
        record["assets"].append(record["assets"][-1])
    elif fault == "legacy":
        files = {k.replace("0.1.15", "0.1.14"): d for k, d in files.items()}
        with pytest.raises(ValueError):
            v.manifest("v0.1.14", files)
        return
    else:
        name = entry if fault == "bytes" else v.EVIDENCE
        item = next(a for a in record["assets"] if a["name"] == name)
        info["installer"]["size"] += 1
        data = b"other" if fault == "bytes" else v.canonical(info)
        item.update(size=len(data), digest="sha256:" + v.digest(data))
        api[f"releases/assets/{item['id']}"] = data
    with pytest.raises(ValueError):
        v.official(TAG, SHA)


@pytest.fixture(scope="module")
def signing_identity():
    from cryptography.hazmat.primitives.asymmetric import rsa

    return rsa.generate_private_key(65537, 3072)


def attach_seal(api, record, path):
    data = Path(path).read_bytes()
    assert Path(path).name == v.SIGNED_RECORD
    api["releases/assets/99"] = data
    record["assets"].append(
        dict(name=v.SIGNED_RECORD, size=len(data), id=99, digest="sha256:" + v.digest(data))
    )


@pytest.mark.parametrize("fault", ["ok", "key", "mismatch", "tamper", "missing"])
def test_signed_publication(monkeypatch, signing_identity, fault):
    from cryptography.hazmat.primitives import serialization as ser

    monkeypatch.setattr(sys.modules[__name__], "TAG", "v0.1.16")
    key = signing_identity
    modulus = format(key.public_key().public_numbers().n, "x")
    monkeypatch.setenv("EIR_RELEASE_MODULUS", modulus)
    api, record, info = make_batch(monkeypatch)
    calls = []

    def gh(action, tag, *args):
        assert tag == TAG
        calls.append(action)
        if action == "edit":
            record["draft"] = False
        else:
            assert action == "upload" and not record["draft"]
            attach_seal(api, record, args[0])

    monkeypatch.setattr(rel, "gh", gh)
    rel.publish(TAG, SHA, 1, record, False)
    assert not calls
    if fault == "key":
        monkeypatch.delenv("EIR_RELEASE_SIGNING_KEY", raising=False)
        with pytest.raises(ValueError):
            rel.publish(TAG, SHA, 1, record, True)
        assert not calls
        return
    if fault == "mismatch":
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(65537, 3072)
    pem = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    monkeypatch.setenv("EIR_RELEASE_SIGNING_KEY", pem.decode())
    assert "EIR_RELEASE_SIGNING_KEY" not in rel.child_env()
    if fault == "mismatch":
        with pytest.raises(ValueError):
            rel.publish(TAG, SHA, 1, record, True)
        assert not calls
        return
    rel.publish(TAG, SHA, 1, record, True)
    assert calls == ["edit", "upload"]
    assert v.official(TAG, SHA)[0] == info
    assert json.loads(v.export_record(TAG, SHA)) == json.loads(api["releases/assets/99"])["record"]
    if fault == "tamper":
        from cryptography.exceptions import InvalidSignature

        envelope = json.loads(api["releases/assets/99"])
        envelope["signature"] = "00" * 384
        raw = api["releases/assets/99"] = v.canonical(envelope)
        record["assets"][-1]["digest"] = "sha256:" + v.digest(raw)
        with pytest.raises(InvalidSignature):
            v.official(TAG, SHA)
    if fault == "missing":
        record["assets"].pop()
        with pytest.raises(KeyError):
            v.official(TAG, SHA)
