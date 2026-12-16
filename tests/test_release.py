"""CI-05. Local GitHub records only."""

import io
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release as rel  # noqa: E402
import verify_release as v  # noqa: E402

pytestmark = pytest.mark.component
TAG = "v0.1.10"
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
    def download(request, timeout):
        assert request.get_header("Accept") == accept
        return io.BytesIO(b"PK\x03\x04")

    monkeypatch.setattr(v.urllib.request, "urlopen", download)
    assert v.request(path, binary=True) == b"PK\x03\x04"


@pytest.fixture
def batch(monkeypatch):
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
            conclusion="success" if i == 1 else None,
        )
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
    info = v.evidence(TAG, SHA, files, 1, 2, DEF, 42)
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
        main["event"] = "pull_request"
    if fault == "branch":
        main["head_branch"] = "dev"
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


def test_contract():
    def read(name):
        return yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text())

    assert not read("release")[True]["workflow_dispatch"]["inputs"]["publish"]["default"]
    assert read("release")["jobs"]["publish"]["environment"] == "release"
    assert list(read("validate")[True]) == ["workflow_call"]
    assert read("validate")["permissions"]["contents"] == "read"
    assert "validate" not in read("ci")["jobs"]
    with pytest.raises(ValueError):
        v.packages(TAG, {v.EVIDENCE: b"bad"})
    for version, sha in v.HISTORY.items():
        v.official("v" + version, sha)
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


def test_new_draft(batch, monkeypatch):
    api, r, _ = batch
    calls = []

    def create(*args):
        assert args[0] == "create" and "--draft" in args
        assert {Path(p).name for p in args[2:5]} == {a["name"] for a in r["assets"]}
        calls.append(args)
        api["releases?per_page=100&page=1"] = [r]

    monkeypatch.setattr(rel, "gh", create)
    for k, value in dict(
        ARTIFACT="42", GITHUB_RUN_ID="2", GITHUB_RUN_ATTEMPT="3", GITHUB_SHA=DEF
    ).items():
        monkeypatch.setenv(k, value)
    rel.publish(TAG, SHA, 1, None, False)
    assert len(calls) == 1 and rel.find_draft(TAG)["id"] == 78
    api["releases?per_page=100&page=1"].append(r)
    with pytest.raises(ValueError):
        rel.find_draft(TAG)
