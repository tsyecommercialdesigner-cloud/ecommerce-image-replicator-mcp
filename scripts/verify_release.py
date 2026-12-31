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


def oid(value, size):
    return (
        size in (40, 64)
        and len(value) == size
        and re.fullmatch("[0-9a-f]+", value)
        and int(value, 16) != 0
    )


def identity(tag, sha):
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) and oid(sha, len(sha)))


def evidence_format(tag, sha):
    identity(tag, sha)
    version = tuple(map(int, tag[1:].split(".")))
    require(tag == "v" + ".".join(map(str, version)))
    if tag[1:] in HISTORY:
        require(HISTORY[tag[1:]] == sha)
        return 0
    require(version >= (0, 1, 10))
    if version <= (0, 1, 12):
        require(len(sha) == 40)
        return 1 if version == (0, 1, 10) else 2
    return 3


# Proposed first Windows release. Confirm before freezing the first candidate.
WINDOWS_FROM = (0, 1, 13)


def windows_name(tag):
    return f"{PACKAGE}-{tag[1:]}-windows.zip"


def windows_required(tag):
    return tuple(map(int, tag[1:].split("."))) >= WINDOWS_FROM


def packages(tag, files):
    prefix = PACKAGE.replace("-", "_") + "-" + tag[1:]
    expected = {prefix + ".tar.gz", prefix + "-py3-none-any.whl"}
    if windows_required(tag):
        expected.add(windows_name(tag))
    require(set(files) == expected)
    require(all(files.values()))
    return [dict(name=k, size=len(v), sha256=digest(v)) for k, v in sorted(files.items())]


def installer_required(tag):
    return tuple(map(int, tag[1:].split("."))) > (0, 1, 14)


SIGNED_RECORD = "release-record.json"


def signed_record_required(tag):
    return tuple(map(int, tag[1:].split("."))) >= (0, 1, 16)


def signing_modulus(raw):
    require(re.fullmatch("[89a-f][0-9a-f]{767}", raw))
    return int(raw, 16)


def public_key(tag, files):
    with zipfile.ZipFile(io.BytesIO(files[windows_name(tag)])) as z:
        return signing_modulus(z.read("release-key.txt").decode("ascii"))


def sealed_record(info, published, files, key):
    """Only the release writer signs. Public replay needs no private material."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    record = member_record(info, published, bootstrap_hash(files), managed(files))
    signature = key.sign(canonical(record), padding.PKCS1v15(), hashes.SHA256())
    return canonical(dict(record=record, signature=signature.hex()))


def verify_seal(raw, info, published, files):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    envelope = json.loads(raw)
    record = member_record(info, published, bootstrap_hash(files), managed(files))
    require(raw == canonical(dict(record=record, signature=envelope["signature"])))
    key = rsa.RSAPublicNumbers(65537, public_key(info["tag"], files)).public_key()
    key.verify(
        bytes.fromhex(envelope["signature"]), canonical(record), padding.PKCS1v15(), hashes.SHA256()
    )


def installer_name(tag):
    return f"{PACKAGE}-{tag[1:]}-win-x64.exe"


def manifest(tag, files, *, trusted_entry=None):
    """Legacy manifests stay byte-identical. Only member replay can omit the EXE."""
    if not installer_required(tag):
        require(trusted_entry is None)
        return packages(tag, files)
    assets = dict(files)
    name = installer_name(tag)
    if name in assets:
        data = assets.pop(name)
        require(data and trusted_entry is None)
        entry = dict(name=name, size=len(data), sha256=digest(data))
    else:
        entry = trusted_entry
        require(
            isinstance(entry, dict)
            and set(entry) == {"name", "size", "sha256"}
            and entry["name"] == name
            and type(entry["size"]) is int
            and entry["size"] > 0
            and oid(entry["sha256"], 64)
        )
    return dict(packages=packages(tag, assets), installer=entry)


def local(directory):
    return {
        p.name: p.read_bytes()
        for p in Path(directory).iterdir()
        if p.name.endswith((".whl", ".tar.gz", ".zip", ".exe"))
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
        require(len(z.namelist()) == len(set(z.namelist())))
        files = {n: z.read(n) for n in z.namelist()}
    manifest(tag, files)
    return files


def run_items(path, field):
    """Read all pages of one run. Stop if the result changes during enumeration."""
    rows = []
    page = 1
    while True:
        data = request(path if page == 1 else path + f"&page={page}")
        if page == 1:
            total = data["total_count"]
        require(data["total_count"] == total and isinstance(data[field], list))
        rows.extend(data[field])
        if len(rows) == total:
            require(len({row["id"] for row in rows}) == total)
            return rows
        require(data[field] and len(rows) < total)
        page += 1


def jobs_for(run_id, attempt):
    path = f"actions/runs/{int(run_id)}/attempts/{int(attempt)}/jobs?per_page=100"
    return run_items(path, "jobs")


def checked_jobs(run, names, jobs=None, *, steps=None):
    if jobs is None:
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
        for required in (steps or {}).get(name, ()):
            matches = [s for s in job.get("steps", []) if s.get("name") == required]
            require(len(matches) == 1 and matches[0].get("conclusion") == "success")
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


def attestation(
    run_id, sha, summary=None, *, full=False, attempt=None, independent=False, installer=False
):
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
        and run["conclusion"] == "success"
    )
    name = "quality" if main else "validate / " + summary
    names = [name]
    if full:
        names += ["validate / build"] + [
            f"validate / {group} ({platform}-latest)"
            for group in ("full", "install")
            for platform in ("windows", "ubuntu")
        ]
    steps = {}
    if independent:
        names.append("release-quality")
        steps[name] = ["Verify frozen packages"]
        steps["release-quality"] = ["Require the verified frozen artifact"]
        steps["validate / build"] = ["Build once"]
        for platform in ("windows", "ubuntu"):
            steps[f"validate / full ({platform}-latest)"] = ["Run preflight and full regression"]
            steps[f"validate / install ({platform}-latest)"] = [
                "Verify frozen packages",
                "Test both frozen packages end to end",
            ]
        steps["validate / install (windows-latest)"].append(
            "Verify historical upgrades and rollbacks"
        )
        if installer:
            steps["validate / install (windows-latest)"].append("Prepare pinned bootstrap runtime")
    jobs = checked_jobs(run, names, steps=steps)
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


def original_record(run, plan, jobs, frozen):
    """The event head is the source. The project plan head is the temporary merge."""
    require(len(plan["sources"]) == 1 and run["head_sha"] == plan["sources"][0])
    require(run["status"] == "completed")
    require(
        (run.get("head_repository") or {}).get("full_name") == REPO
        and run.get("head_branch") == "dev"
    )
    expected = dict(
        schema="pr-candidate-v1",
        repository=REPO,
        run=str(run["id"]),
        attempt=str(run["run_attempt"]),
        pr=str(plan["pr"]),
        base=plan["base"],
        head=plan["sources"][0],
        candidate=plan["head"],
        tree=plan["inputs"]["tree"],
    )
    names = [
        "Record third-layer candidate",
        "Preserve third-layer candidate",
        "Select project checks",
    ]
    steps = next(job["steps"] for job in jobs if job["name"] == "plan")
    ordered = sorted((step for step in steps if step["name"] in names), key=lambda s: s["number"])
    require(
        [s["name"] for s in ordered] == names and all(s["conclusion"] == "success" for s in ordered)
    )
    require(len({s["number"] for s in ordered}) == len(names))
    if frozen is None:
        name = f"pr-candidate-v1-{run['id']}-{run['run_attempt']}"
        items = run_items(f"actions/runs/{run['id']}/artifacts?per_page=100", "artifacts")
        matches = [item for item in items if item["name"] == name]
        require(len(matches) == 1)
        item = matches[0]
        require(item["expired"] is False and item["workflow_run"]["id"] == run["id"])
        raw = request(f"actions/artifacts/{int(item['id'])}/zip", True)
        require(item["digest"] == "sha256:" + digest(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(z.namelist() == ["candidate.json"] and z.infolist()[0].file_size <= 4096)
            frozen = dict(
                id=item["id"], digest=item["digest"], record=json.loads(z.read("candidate.json"))
            )
    require(
        type(frozen["id"]) is int
        and frozen["id"] > 0
        and re.fullmatch("sha256:[a-f0-9]{64}", frozen["digest"])
    )
    require(frozen["record"] == expected)
    return frozen


def valid_source(pr, branch, run):
    if run is not None:
        source = run.get("head_branch")
        require(isinstance(source, str) and source and source == pr["head"].get("ref"))
    return branch != "main" or (
        pr["head"]["ref"] == "dev" and (pr["head"].get("repo") or {}).get("full_name") == REPO
    )


def verify_merge(plan, target, *, pending=False, checked_at=None, run=None, original=False):
    branch, base, sources = plan["branch"], plan["base"], plan["sources"]
    require(
        branch in ("main", "dev")
        and sources
        and all(
            oid(s, len(target))
            for s in [target, base, plan["head"], plan["inputs"]["tree"], *sources]
        )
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
            if original:
                require(
                    pr["base"]["sha"] == base
                    and pr["base"]["repo"]["full_name"] == REPO
                    and pr["created_at"] <= run["created_at"] <= checked_at
                )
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
            and (checked_at is None or checked_at <= pr["merged_at"])
            and pr["base"]["ref"] == branch
            and pr["head"]["sha"] == source
            and valid_source(pr, branch, run if single else None)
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
            and valid_source(pr, branch, run)
            and pr["merge_commit_sha"] == plan["head"]
        )
    else:
        ref = urllib.parse.quote(run["head_branch"].removeprefix("refs/heads/"), safe="/")
        require(ref and request("git/ref/heads/" + ref)["object"]["sha"] == plan["head"])
    verify_merge(plan, plan["head"], pending=True)


def verify_candidate(
    run_id,
    target,
    plan=None,
    branch="main",
    *,
    before_merge=False,
    attempt=None,
    legacy=False,
    replay=None,
):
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
    original = jobs_for(run["id"], run["run_attempt"])
    checksum = digest(canonical(plan))
    platforms = ["windows", "ubuntu"] if branch == "main" else ["windows"]
    checks = [f"checks {p}-latest {checksum}" for p in platforms]
    steps = {}
    if not legacy:
        require(plan.get("scope") in ("regular", "docs"))
        steps["quality"] = ["Require actual successful checks"]
        required = ["Run selected PR tests"]
        if branch == "main" and plan["scope"] == "regular":
            required.append("Verify clean managed installation (main integration)")
        steps.update(dict.fromkeys(checks, required))
    jobs = checked_jobs(run, ["plan", "quality", *checks], original, steps=steps)
    proof = {}
    if (
        branch == "main"
        and run["event"] == "pull_request"
        and (replay is None or "original" in replay)
    ):
        proof["original"] = original_record(
            run, plan, original, None if replay is None else replay["original"]
        )
    # main accepts only this repository's dev tree, including the last queued source.
    # Keep the earlier evidence formats on their original verification path.
    if branch == "main" and (replay is None or proof):
        sha = plan["sources"][-1]
        require(oid(sha, len(plan["head"])))
        source = request("commits/" + sha)
        require(source["sha"] == sha and source["commit"]["tree"]["sha"] == plan["inputs"]["tree"])
    if before_merge:
        require(target is None)
        verify_current(plan, run)
    else:
        completed = next(j.get("completed_at") for j in original if j["name"] == "quality")
        require(bool(completed))
        verify_merge(
            plan, target, checked_at=completed, run=None if legacy else run, original=bool(proof)
        )
    if replay is None:
        latest = _run(run_id)
        require(
            latest["run_attempt"] == run["run_attempt"]
            and latest["status"] == "completed"
            and latest["conclusion"] == "success"
            and latest["head_sha"] == run["head_sha"]
        )
    return dict(
        **proof,
        plan=plan,
        jobs=jobs,
        job_id=jobs["quality"],
        run_id=run["id"],
        attempt=run["run_attempt"],
        event=run["event"],
        workflow=run["path"],
        sha=run["head_sha"],
    )


def candidate_evidence(candidate, sha, *, legacy):
    require(isinstance(candidate, dict) and "plan" in candidate and "jobs" in candidate)
    require(candidate["event"] in ("pull_request", "merge_group"))
    return verify_candidate(
        candidate["run_id"],
        sha,
        candidate["plan"],
        attempt=candidate["attempt"],
        legacy=legacy,
        replay=candidate,
    )


def verification_jobs(info):
    if info["format"] == 0:
        return ()
    return info["main" if info["format"] == 1 else "candidate"], info["release"]


def verify_publication(publication, tag, sha, validation, number, writer):
    """Only the creating job may read back its own still-running attempt."""
    run_id, attempt = publication["run_id"], publication["attempt"]
    run = _run(run_id, attempt)
    require(
        run["id"] == run_id
        and run["repository"]["full_name"] == REPO
        and run["path"] == ".github/workflows/release.yml"
        and run["event"] == "workflow_dispatch"
        and run["head_branch"] == "main"
        and oid(run["head_sha"], len(sha))
    )
    name = f"publish {tag} {sha} {validation}-{number}"
    jobs = jobs_for(run_id, attempt)
    if writer is None:
        require(run["conclusion"] == "success")
        checked_jobs(run, [name], jobs)
        return
    require(writer == (run_id, attempt, run["head_sha"]))
    matches = [job for job in jobs if job["name"] == name]
    require(len(matches) == 1)
    job = matches[0]
    require(
        job["run_id"] == run_id
        and job.get("run_attempt", attempt) == attempt
        and job["head_sha"] == run["head_sha"]
        and all(
            item["status"] == "in_progress" and item["conclusion"] is None for item in (run, job)
        )
    )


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
    publication=None,
    writer=None,
):
    kind = evidence_format(tag, sha)
    require(kind in (1, 2, 3) and len(sha) == len(definition))
    identity(tag, definition)
    bundle = manifest(tag, files)
    checksum = digest(canonical(bundle))
    summary = f"verify {sha} {checksum}"
    if kind == 3:
        # v0.1.13 predates original records. Never infer legacy mode from missing assets.
        if tag != "v0.1.13" and main["event"] == "pull_request":
            require(isinstance(main.get("original"), dict))
        require(isinstance(publication, dict) and set(publication) == {"run_id", "attempt"})
        require(
            all(type(x) is int and x > 0 for x in publication.values())
            and publication["run_id"] != int(release)
        )
        require(release_attempt is not None and int(artifact) > 0)
        verify_publication(publication, tag, sha, release, release_attempt, writer)
        summary += f" {main['run_id']}-{main['attempt']} {artifact}"
    else:
        require(publication is None)
    return dict(
        format=kind,
        repository=REPO,
        tag=tag,
        version=tag[1:],
        target=sha,
        **(bundle if installer_required(tag) else dict(packages=bundle)),
        manifest_sha256=checksum,
        artifact_id=int(artifact),
        **(
            {"main": attestation(main, sha, attempt=main_attempt)}
            if kind == 1
            else {"candidate": candidate_evidence(main, sha, legacy=kind == 2)}
        ),
        **({"publication": publication} if kind == 3 else {}),
        release=attestation(
            release,
            definition,
            summary,
            full=kind >= 2,
            attempt=release_attempt,
            independent=kind == 3,
            installer=installer_required(tag),
        ),
    )


def local_evidence(tag, sha, files, raw, *, trusted_entry=None):
    """Check bytes and version boundaries. Caller authenticates the record separately."""
    kind = evidence_format(tag, sha)
    info = json.loads(raw)
    require(kind in (1, 2, 3) and raw == canonical(info) and info["format"] == kind)
    require(
        info["repository"] == REPO
        and info["tag"] == tag
        and info["target"] == sha
        and info["version"] == tag[1:]
    )
    require(
        ("main" in info) == (kind == 1)
        and ("candidate" in info) == (kind >= 2)
        and ("publication" in info) == (kind == 3)
        and "release" in info
    )
    bundle = manifest(tag, files, trusted_entry=trusted_entry)
    require(("installer" in info) == installer_required(tag))
    if installer_required(tag):
        require(info["installer"] == bundle["installer"])
    require(info["packages"] == (bundle["packages"] if installer_required(tag) else bundle))
    require(info["manifest_sha256"] == digest(canonical(bundle)))
    return info


def verify_assets(record, tag, sha, draft=False, *, writer=None, before_seal=False):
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
    seal = None
    if signed_record_required(tag) and not draft and not before_seal:
        seal = files.pop(SIGNED_RECORD)
    raw = files.pop(EVIDENCE)
    info = local_evidence(tag, sha, files, raw)
    kind = info["format"]
    group = "main" if kind == 1 else "candidate"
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
        publication=info.get("publication"),
        writer=writer,
    )
    require(canonical(expected) == canonical(info))
    if seal is not None:
        verify_seal(seal, info, record["published_at"], files)
    return info, files


def bootstrap_hash(files):
    archives = [data for name, data in files.items() if name.endswith("-windows.zip")]
    if not archives:
        return None
    require(len(archives) == 1)
    with zipfile.ZipFile(io.BytesIO(archives[0])) as archive:
        return digest(archive.read("scripts/maintenance-entry.ps1"))


def managed(files):
    archives = [data for name, data in files.items() if name.endswith("-windows.zip")]
    if not archives:
        return {}
    with zipfile.ZipFile(io.BytesIO(archives[0])) as archive:
        (wheel,) = [name for name in files if name.endswith(".whl")]
        require(archive.read(wheel) == files[wheel])
        return {
            name: digest(archive.read(name))
            for name in ("pyproject.toml", "uv.lock", "runtime.txt", wheel)
        }


def member_record(info, published, bootstrap=None, application=None):
    """Reproduce the external pins from the exact release evidence."""
    require(published)
    return dict(
        **({"managed": application} if application else {}),
        repository=REPO,
        platform="windows-x86_64",
        tag=info["tag"],
        target=info["target"],
        published=published,
        format=info["format"],
        bootstrap_sha256=bootstrap,
        evidence_sha256=digest(canonical(info)),
        packages=info["packages"],
        **({"installer": info["installer"]} if "installer" in info else {}),
        attempts=[(j["run_id"], j["attempt"]) for j in verification_jobs(info)],
        publication=info.get("publication"),
    )


def verify_local(tag, sha, pins, directory):
    """The operator supplies the trusted record separately from the downloads."""
    require(pins.resolve().parent != directory.resolve())
    trusted = json.loads(pins.read_bytes())
    raw = (directory / EVIDENCE).read_bytes()
    require(trusted["evidence_sha256"] == digest(raw))
    files = local(directory)
    entry = None if installer_name(tag) in files else trusted.get("installer")
    info = local_evidence(tag, sha, files, raw, trusted_entry=entry)
    expected = member_record(info, trusted["published"], bootstrap_hash(files), managed(files))
    require(canonical(trusted) == canonical(expected))
    return info


def export_record(tag, sha):
    record = request("releases/tags/" + tag)
    info, files = verify_assets(record, tag, sha)
    return canonical(
        member_record(info, record["published_at"], bootstrap_hash(files), managed(files))
    )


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
    parser.add_argument("--attempt", type=int)
    parser.add_argument("--run", type=int, required=True)
    args = parser.parse_args()
    try:
        result = verify_candidate(
            args.run,
            args.target,
            branch=args.branch,
            before_merge=args.before_merge,
            attempt=args.attempt,
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile):
        if args.before_merge:
            parser.error("无法确认当前候选和必需作业，请检查读取权限，刷新 PR 或重新入队后复核。")
        raise
    print(json.dumps(result))
