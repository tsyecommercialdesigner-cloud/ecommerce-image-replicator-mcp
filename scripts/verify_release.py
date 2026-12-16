"""GitHub read-only provenance shared by release automation and Windows maintenance."""

import hashlib
import io
import json
import os
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

PACKAGE = "ecommerce-image-replicator-mcp"
REPO = "tsyecommercialdesigner-cloud/" + PACKAGE
EVIDENCE = "release-evidence.json"
HISTORY = {
    "0.1.7": "88ef28e76bdcd2cf7f3738e25e157ff7841a6cb3",
    "0.1.8": "4fc5cd50f3100727be0a56031892ee78e17a356b",
    "0.1.9": "2d7c1bca7bd875c256ad21335e7f9f57fc89f6f5",
}


def require(condition):
    if not condition:
        raise ValueError("Release identity, job or attachment mismatch")


def request(path, binary=False, missing=False):
    # Actions ZIP redirects require the API media type, even for a binary response.
    asset = binary and path.startswith("releases/assets/")
    headers = {"Accept": "application/octet-stream" if asset else "application/vnd.github+json"}
    req = urllib.request.Request(
        "https://api.github.com/repos/" + REPO + "/" + path, headers=headers
    )
    if token := os.getenv("GH_TOKEN"):
        req.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return r.read() if binary else json.load(r)
    except urllib.error.HTTPError as e:
        if missing and e.code == 404:
            return None
        raise


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf8"
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(tag, sha):
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) and re.fullmatch("[a-f0-9]{40}", sha))


def packages(tag, files):
    prefix = PACKAGE.replace("-", "_") + "-" + tag[1:]
    require(set(files) == {prefix + ".tar.gz", prefix + "-py3-none-any.whl"})
    require(all(files.values()))
    return [dict(name=k, size=len(v), sha256=digest(v)) for k, v in sorted(files.items())]


def local(directory):
    return {
        p.name: p.read_bytes()
        for p in Path(directory).iterdir()
        if p.name.endswith((".whl", ".tar.gz"))
    }


def frozen(tag, artifact, run, attempt):
    meta = request(f"actions/artifacts/{int(artifact)}")
    require(
        meta["id"] == int(artifact)
        and not meta["expired"]
        and meta["workflow_run"]["id"] == int(run)
        and meta["name"] == f"packages-{attempt}"
    )
    with zipfile.ZipFile(io.BytesIO(request(f"actions/artifacts/{int(artifact)}/zip", True))) as z:
        require(len(z.namelist()) == 2)
        files = {n: z.read(n) for n in z.namelist()}
    packages(tag, files)
    return files


def attestation(run_id, sha, summary=None):
    path = f"actions/runs/{int(run_id)}"
    run = request(path)
    main = summary is None
    workflow = ".github/workflows/" + ("ci.yml" if main else "release.yml")
    event = "push" if main else "workflow_dispatch"
    attempt = int(run["run_attempt"])
    require(
        run["repository"]["full_name"] == REPO
        and run["id"] == int(run_id)
        and run["path"] == workflow
        and run["event"] == event
        and run["head_branch"] == "main"
        and run["head_sha"] == sha
        and (not main or run["conclusion"] == "success")
    )
    jobs = request(f"{path}/attempts/{attempt}/jobs?per_page=100")
    require(len(jobs["jobs"]) == jobs["total_count"])
    name = "quality" if main else "validate / " + summary
    (job,) = [j for j in jobs["jobs"] if j["name"] == name]
    require(
        job["conclusion"] == "success"
        and job["run_id"] == int(run_id)
        and job["head_sha"] == sha
        and job.get("run_attempt", attempt) == attempt
    )
    return dict(
        workflow=workflow,
        event=event,
        run_id=int(run_id),
        attempt=attempt,
        sha=sha,
        job_id=job["id"],
        job=name,
    )


def evidence(tag, sha, files, main, release, definition, artifact):
    identity(tag, sha)
    identity(tag, definition)
    items = packages(tag, files)
    checksum = digest(canonical(items))
    return dict(
        format=1,
        repository=REPO,
        tag=tag,
        version=tag[1:],
        target=sha,
        packages=items,
        manifest_sha256=checksum,
        artifact_id=int(artifact),
        main=attestation(main, sha),
        release=attestation(release, definition, f"verify {sha} {checksum}"),
    )


def verify_assets(record, tag, sha, draft=False):
    identity(tag, sha)
    require(
        record["tag_name"] == tag and record["draft"] is draft and record["prerelease"] is False
    )
    if draft:
        require(record["target_commitish"] == sha)
    else:
        require(request("commits/" + tag)["sha"] == sha)
    files = {}
    for asset in record["assets"]:
        name = asset["name"]
        data = request(f"releases/assets/{int(asset['id'])}", True)
        require(
            name not in files
            and len(data) == asset["size"]
            and asset["digest"] == "sha256:" + digest(data)
        )
        files[name] = data
    raw = files.pop(EVIDENCE)
    info = json.loads(raw)
    require(raw == canonical(info))
    expected = evidence(
        tag,
        sha,
        files,
        info["main"]["run_id"],
        info["release"]["run_id"],
        info["release"]["sha"],
        info["artifact_id"],
    )
    require(canonical(expected) == canonical(info))
    return info, files


def official(tag, sha):
    identity(tag, sha)
    if tag[1:] in HISTORY:
        require(HISTORY[tag[1:]] == sha)
        return None
    record = request("releases/tags/" + tag)
    info, _ = verify_assets(record, tag, sha)
    return info, record["published_at"]
