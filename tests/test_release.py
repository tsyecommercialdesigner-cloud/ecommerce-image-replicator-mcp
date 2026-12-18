"""CI-05. Local GitHub records only."""

import io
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
TAG = "v" + tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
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
        pr["head"]["ref"] = "feature/sync"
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
    del api["git/ref/heads/" + branch]
    with pytest.raises(KeyError):
        check()


def make_batch(monkeypatch, merged_plan=None):
    prefix = v.PACKAGE.replace("-", "_") + "-" + TAG[1:]
    files = {prefix + ".tar.gz": b"source", prefix + "-py3-none-any.whl": b"wheel"}
    digest = v.digest(v.canonical(v.packages(TAG, files)))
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
            merged_at="today",
            merge_commit_sha=SHA,
            base=dict(ref="main"),
            head=dict(sha=source, ref="dev"),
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
        candidate = v.verify_candidate(1, SHA)
        extra = [
            "validate / build",
            *[
                f"validate / {g} ({o}-latest)"
                for g in ("full", "install")
                for o in ("windows", "ubuntu")
            ],
        ]
        data = api["actions/runs/2/attempts/3/jobs?per_page=100"]
        data["jobs"].extend(
            [dict(data["jobs"][0], name=name, id=60 + i) for i, name in enumerate(extra)]
        )
        data["total_count"] = len(data["jobs"])
    info = v.evidence(TAG, SHA, files, candidate, 2, DEF, 42)
    assets = []
    for i, (name, data) in enumerate((files | {v.EVIDENCE: v.canonical(info)}).items()):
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


@pytest.mark.parametrize("tag", ["v0.1.10", TAG])
@pytest.mark.parametrize("number", [1, 2])
def test_frozen_attempt_survives_rerun(monkeypatch, tag, number):
    monkeypatch.setattr(sys.modules[__name__], "TAG", tag)
    api, record, info = make_batch(monkeypatch)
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


@pytest.mark.parametrize("tag", ["v0.1.10", TAG])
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
        return yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text())

    assert not read("release")[True]["workflow_dispatch"]["inputs"]["publish"]["default"]
    assert read("release")["jobs"]["publish"]["environment"] == "release"
    assert list(read("validate")[True]) == ["workflow_call"]
    assert read("validate")["permissions"]["contents"] == "read"
    inputs = read("release")[True]["workflow_dispatch"]["inputs"]
    assert inputs["candidate_run_id"]["required"] and "main_run_id" not in inputs
    assert validate_matrix(read("validate"))
    assert "validate" not in read("ci")["jobs"]
    validate = (ROOT / ".github/workflows/validate.yml").read_text()
    entry = (ROOT / "scripts/ci/release.ps1").read_text(encoding="utf8")
    for stage in ("full", "build", "install"):
        steps = read("validate")["jobs"][stage]["steps"]
        assert any(s.get("run") == f"./scripts/ci/release.ps1 -Stage {stage}" for s in steps)
    assert "scripts/check.py --level release" in entry
    assert entry.count("uv build") == 1 and "scripts/verify_candidate_install.py dist" in entry
    assert "pip-audit" in entry and "workflow_dispatch" in entry
    assert not inputs["create_draft"]["default"]
    jobs = read("release")["jobs"]
    assert jobs["verify"]["name"] == "release-quality"
    assert jobs["publish"]["environment"] == "release"
    assert "(inputs.create_draft || inputs.publish)" in jobs["publish"]["if"]
    assert "needs.verify.result == 'success'" in jobs["publish"]["if"]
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


def test_preflight(batch, monkeypatch):
    api, r, _ = batch
    monkeypatch.setenv("GITHUB_REPOSITORY", v.REPO)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")

    def git(cmd, *args):
        if cmd == "merge-base":
            assert args == ("--is-ancestor", SHA, "HEAD")
            return ""
        return (ROOT / args[0].split(":")[1]).read_text("utf8")

    monkeypatch.setattr(rel, "git", git)
    api["git/ref/tags/" + TAG] = None
    assert rel.preflight(TAG, SHA, 1) == r
    api["git/ref/tags/" + TAG] = True
    api["commits/" + TAG]["sha"] = DEF
    with pytest.raises(ValueError):
        rel.preflight(TAG, SHA, 1)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/dev")
    with pytest.raises(ValueError):
        rel.preflight(TAG, SHA, 1)


@pytest.mark.parametrize("public", [False, True])
def test_new_draft(batch, monkeypatch, public):
    api, r, _ = batch
    api["actions/runs/2"].update(status="in_progress", conclusion=None)
    calls = []

    def create(*args):
        if args[0] == "edit":
            assert public and args[2] == "--draft=false"
            r["draft"] = False
            calls.append(args)
            return
        assert args[0] == "create" and "--draft" in args
        assert {Path(p).name for p in args[2:5]} == {a["name"] for a in r["assets"]}
        calls.append(args)
        api["releases?per_page=100&page=1"] = [r]

    monkeypatch.setattr(rel, "gh", create)
    for k, value in dict(
        ARTIFACT="42", GITHUB_RUN_ID="2", GITHUB_RUN_ATTEMPT="3", GITHUB_SHA=DEF
    ).items():
        monkeypatch.setenv(k, value)
    rel.publish(TAG, SHA, 1, None, public)
    if public:
        assert [call[0] for call in calls] == ["create", "edit"]
        with pytest.raises(ValueError):
            v.official(TAG, SHA)
        api["actions/runs/2"].update(status="completed", conclusion="success")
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
    assert v.evidence_format("v0.1.100", SHA) == 2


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


def test_merged_git_tree(tmp_path, monkeypatch):
    import subprocess

    import ci_policy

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
        "pull_request": {"base": {"sha": base, "ref": "main"}, "head": {"sha": src, "ref": "dev"}},
    }
    plan = ci_policy.candidate_plan(
        ci_policy.plan("pull_request", data, "refs/pull/3/merge", head), data
    )
    assert head != target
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
    public["draft"] = False
    git("tag", TAG, target)
    git("checkout", "-q", src)
    (tmp_path / "MANUAL.md").write_text(draft.replace("待确认", "已核对"), encoding="utf8")
    monkeypatch.setenv("BASELINE", src)
    git("add", "MANUAL.md")
    git("commit", "-qm", "backfill")
    monkeypatch.setattr(check_manual, "ROOT", tmp_path)
    url = "https://github.com/" + v.REPO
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
            *[f"{p['name']} | {p['size']} | {p['sha256']}" for p in info["packages"]],
        ]
    )
    old = rerun(records, 1)
    release_attempt = rerun(records, 2)
    check_manual.published(section, TAG, target)
    monkeypatch.setitem(maintenance.RELEASE, "official", v.official)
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
def test_preflight_rejects(batch, monkeypatch, fault):
    api, record, _ = batch
    for key, val in {
        "GITHUB_REPOSITORY": v.REPO,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
    }.items():
        monkeypatch.setenv(key, val)

    def git(cmd, *args):
        if cmd == "merge-base":
            if fault == "ancestor":
                raise ValueError("unrelated")
            return ""
        raw = (ROOT / args[0].split(":")[1]).read_text("utf8")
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
        rel.preflight("v0.1.10" if fault == "old" else TAG, SHA, 1)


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
        PHASE="publish", CANDIDATE_RUN="1", TAG=TAG, TARGET=SHA, DRAFT_ID="99"
    ).items():
        monkeypatch.setenv(k, value)
    with pytest.raises(ValueError):
        rel.main()
