"""GitHub read-only provenance shared by release automation and Windows maintenance."""

import hashlib
import io
import json
import os
import re
import urllib.error
import urllib.parse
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


def evidence_format(tag, sha):
    identity(tag, sha)
    version = tuple(map(int, tag[1:].split(".")))
    require(tag == "v" + ".".join(map(str, version)))
    if tag[1:] in HISTORY:
        require(HISTORY[tag[1:]] == sha)
        return 0
    require(version >= (0, 1, 10))
    return 1 if version == (0, 1, 10) else 2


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


def jobs_for(run_id, attempt):
    path = f"actions/runs/{int(run_id)}/attempts/{int(attempt)}/jobs?per_page=100"
    jobs = []
    page = 1
    while True:
        data = request(path if page == 1 else path + f"&page={page}")
        jobs.extend(data["jobs"])
        if len(jobs) == data["total_count"]:
            return jobs
        require(data["jobs"] and len(jobs) < data["total_count"])
        page += 1


def checked_jobs(run, names):
    jobs = jobs_for(run["id"], run["run_attempt"])
    results = {}
    for name in names:
        matches = [j for j in jobs if j["name"] == name]
        require(len(matches) == 1)
        job = matches[0]
        require(
            job["conclusion"] == "success"
            and job["run_id"] == run["id"]
            and job["head_sha"] == run["head_sha"]
            and job.get("run_attempt", run["run_attempt"]) == run["run_attempt"]
        )
        results[name] = job["id"]
    require(len(set(results.values())) == len(names))
    return results


def _run(run_id: int, attempt: int | None = None) -> dict:
    """Use the latest attempt only for initial collection, never to replace frozen evidence."""
    path = f"actions/runs/{int(run_id)}"
    if attempt is None:
        return request(path)
    require(type(attempt) is int and attempt > 0)
    run = request(f"{path}/attempts/{attempt}")
    require(run["run_attempt"] == attempt)
    return run


def attestation(run_id, sha, summary=None, *, full=False, attempt=None, publishing=None):
    run = _run(run_id, attempt)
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
        and (
            run["conclusion"] == "success"
            or (
                not main
                and publishing == (run["id"], attempt)
                and run.get("status") == "in_progress"
                and run["conclusion"] is None
            )
        )
    )
    name = "quality" if main else "validate / " + summary
    names = [name]
    if full:
        names += ["validate / build"] + [
            f"validate / {group} ({platform}-latest)"
            for group in ("full", "install")
            for platform in ("windows", "ubuntu")
        ]
    jobs = checked_jobs(run, names)
    return dict(
        workflow=workflow,
        event=event,
        run_id=int(run_id),
        attempt=attempt,
        sha=sha,
        job_id=jobs[name],
        **({"jobs": jobs} if full else {}),
        job=name,
    )


def build_inputs(tree):
    # The tree covers uv.lock, pyproject.toml, .python-version and workflow files.
    return dict(tree=tree, uv="0.12.23", python="3.12.14", build="uv build")


def read_plan(run):
    name = f"candidate-{run['run_attempt']}"
    data = request(f"actions/runs/{run['id']}/artifacts?name={name}")
    require(data["total_count"] == 1)
    item = data["artifacts"][0]
    require(
        not item["expired"] and item["name"] == name and item["workflow_run"]["id"] == run["id"]
    )
    raw = request(f"actions/artifacts/{int(item['id'])}/zip", True)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return json.loads(z.read("candidate.json"))


def verify_merge(plan, target, *, pending=False):
    branch, base, sources = plan["branch"], plan["base"], plan["sources"]
    require(
        branch in ("main", "dev")
        and sources
        and all(re.fullmatch("[0-9a-f]{40}", s) for s in [target, base, plan["head"], *sources])
    )
    single = plan["event"] == "pull_request"
    if single:
        require(len(sources) == 1 and type(plan["pr"]) is int)
    else:
        require(plan["event"] == "merge_group" and plan["pr"] is None)
    current = target
    for source in reversed(sources):
        commit = request("commits/" + current)
        require(commit["sha"] == current)
        if current == target:
            require(plan["inputs"] == build_inputs(commit["commit"]["tree"]["sha"]))
        parents = [p["sha"] for p in commit["parents"]]
        require(len(parents) == 2 and parents[1] == source)
        if pending:
            current = parents[0]
            continue
        if single:
            pr = request(f"pulls/{plan['pr']}")
            require(pr["number"] == plan["pr"] and pr["merged"])
        else:
            prs = request(f"commits/{current}/pulls")
            matches = [
                pr
                for pr in prs
                if pr["merged_at"]
                and pr["merge_commit_sha"] == current
                and pr["base"]["ref"] == branch
                and pr["head"]["sha"] == source
            ]
            require(len(matches) == 1)
            pr = matches[0]
        require(
            pr["merge_commit_sha"] == current
            and pr["base"]["ref"] == branch
            and pr["head"]["sha"] == source
            and (branch != "main" or pr["head"]["ref"] == "dev")
        )
        current = parents[0]
    require(current == base)


def verify_current(plan: dict, run: dict) -> None:
    """Check live PR or queue refs and ordered parents before allowing reuse of a CI run."""
    branch = plan["branch"]
    require(branch in ("dev", "main"))
    require(request("git/ref/heads/" + branch)["object"]["sha"] == plan["base"])
    if plan["event"] == "pull_request":
        pr = request(f"pulls/{int(plan['pr'])}")
        require(
            pr["number"] == plan["pr"]
            and pr["state"] == "open"
            and not pr["merged"]
            and pr["base"]["ref"] == branch
            and pr["base"]["sha"] == plan["base"]
            and pr["head"]["sha"] == plan["sources"][0]
            and (branch != "main" or pr["head"]["ref"] == "dev")
            and pr["merge_commit_sha"] == plan["head"]
        )
    else:
        ref = urllib.parse.quote(run["head_branch"].removeprefix("refs/heads/"), safe="/")
        require(ref and request("git/ref/heads/" + ref)["object"]["sha"] == plan["head"])
    verify_merge(plan, plan["head"], pending=True)


def verify_candidate(run_id, target, plan=None, branch="main", *, before_merge=False, attempt=None):
    run = _run(run_id, attempt)
    require(
        run["id"] == int(run_id)
        and run["repository"]["full_name"] == REPO
        and run["path"] == ".github/workflows/ci.yml"
        and run["conclusion"] == "success"
        and run["event"] in ("pull_request", "merge_group")
    )
    if plan is None:
        plan = read_plan(run)
    require(plan["event"] == run["event"] and plan["branch"] == branch)
    if run["event"] == "pull_request":
        require(run["head_sha"] in (plan["sources"][0], plan["head"]))
    else:
        require(run["head_sha"] == plan["head"])
    if not before_merge:
        verify_merge(plan, target)
    checksum = digest(canonical(plan))
    platforms = ["windows", "ubuntu"] if branch == "main" else ["windows"]
    jobs = checked_jobs(
        run, ["plan", "quality", *[f"checks {p}-latest {checksum}" for p in platforms]]
    )
    if before_merge:
        require(target is None)
        verify_current(plan, run)
    return dict(
        plan=plan,
        jobs=jobs,
        job_id=jobs["quality"],
        run_id=run["id"],
        attempt=run["run_attempt"],
        event=run["event"],
        workflow=run["path"],
        sha=run["head_sha"],
    )


def candidate_evidence(candidate, sha):
    require(isinstance(candidate, dict) and "plan" in candidate and "jobs" in candidate)
    require(candidate["event"] in ("pull_request", "merge_group"))
    return verify_candidate(
        candidate["run_id"], sha, candidate["plan"], attempt=candidate["attempt"]
    )


def verification_jobs(info):
    if info["format"] == 0:
        return ()
    return info["main" if info["format"] == 1 else "candidate"], info["release"]


def evidence(
    tag,
    sha,
    files,
    main,
    release,
    definition,
    artifact,
    *,
    main_attempt=None,
    release_attempt=None,
    publishing=None,
):
    kind = evidence_format(tag, sha)
    require(kind in (1, 2))
    identity(tag, definition)
    items = packages(tag, files)
    checksum = digest(canonical(items))
    return dict(
        format=kind,
        repository=REPO,
        tag=tag,
        version=tag[1:],
        target=sha,
        packages=items,
        manifest_sha256=checksum,
        artifact_id=int(artifact),
        **(
            {"main": attestation(main, sha, attempt=main_attempt)}
            if kind == 1
            else {"candidate": candidate_evidence(main, sha)}
        ),
        release=attestation(
            release,
            definition,
            f"verify {sha} {checksum}",
            full=kind == 2,
            attempt=release_attempt,
            publishing=publishing,
        ),
    )


def verify_assets(record, tag, sha, draft=False, *, publishing=None):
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
    kind = evidence_format(tag, sha)
    require(kind in (1, 2) and raw == canonical(info) and info.get("format") == kind)
    group = "main" if kind == 1 else "candidate"
    require(group in info and ("main" if kind == 2 else "candidate") not in info)
    require(info.get("target") == sha and info.get("tag") == tag and "release" in info)
    expected = evidence(
        tag,
        sha,
        files,
        info[group]["run_id"] if kind == 1 else info[group],
        info["release"]["run_id"],
        info["release"]["sha"],
        info["artifact_id"],
        main_attempt=info[group]["attempt"],
        release_attempt=info["release"]["attempt"],
        publishing=publishing,
    )
    require(canonical(expected) == canonical(info))
    return info, files


def official(tag, sha):
    kind = evidence_format(tag, sha)
    record = request("releases/tags/" + tag)
    if not kind:
        require(
            record["tag_name"] == tag and record["draft"] is False and record["prerelease"] is False
        )
        require(request("commits/" + tag)["sha"] == sha)
        return {"format": 0, "target": sha, "packages": []}, record["published_at"]
    info, _ = verify_assets(record, tag, sha)
    return info, record["published_at"]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Read-only candidate verification")
    parser.add_argument("--branch", choices=["dev", "main"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--target")
    mode.add_argument("--before-merge", action="store_true")
    parser.add_argument("--run", type=int, required=True)
    args = parser.parse_args()
    try:
        result = verify_candidate(
            args.run, args.target, branch=args.branch, before_merge=args.before_merge
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile):
        if args.before_merge:
            parser.error("无法确认当前候选和必需作业，请检查读取权限，刷新 PR 或重新入队后复核。")
        raise
    print(json.dumps(result))
