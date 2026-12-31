"""Only the protected release job can write. Never run a downloaded package here."""

import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path

import verify_release as vr


def child_env():
    return {k: v for k, v in os.environ.items() if k != "EIR_RELEASE_SIGNING_KEY"}


def git(*args):
    return subprocess.check_output(["git", *args], env=child_env()).decode().strip()


def preflight(tag, sha, main, attempt):
    vr.require(vr.evidence_format(tag, sha) == 3)
    vr.require(
        os.environ["GITHUB_REPOSITORY"] == vr.REPO
        and os.environ["GITHUB_REF"] == "refs/heads/main"
        and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    )
    size = {"sha1": 40, "sha256": 64}.get(git("rev-parse", "--show-object-format=storage"))
    vr.require(vr.oid(sha, size) and vr.oid(os.environ["GITHUB_SHA"], size))
    git("merge-base", "--is-ancestor", sha, "HEAD")
    project = tomllib.loads(git("show", sha + ":pyproject.toml"))["project"]
    lock = tomllib.loads(git("show", sha + ":uv.lock"))
    vr.require(
        project["name"] == vr.PACKAGE
        and "v" + project["version"] == tag
        and [p["version"] for p in lock["package"] if p["name"] == vr.PACKAGE] == [tag[1:]]
    )
    if not os.getenv("DRAFT_ID"):
        vr.verify_candidate(main, sha, attempt=attempt)
    # On resume the protected job verifies the original plan from the draft.
    existing = vr.request("git/ref/tags/" + tag, missing=True)
    if existing:
        vr.require(vr.request("commits/" + tag)["sha"] == sha)
    record = vr.request("releases/tags/" + tag, missing=True)
    if record:
        vr.require(record["draft"])
    return record


def gh(*args):
    subprocess.run(
        ["gh", "release", *args, "--repo", vr.REPO], check=True, timeout=180, env=child_env()
    )


def find_draft(tag):
    # Draft releases require push access. The by-tag endpoint is for published releases.
    page = 1
    matches = []
    while True:
        records = vr.request(f"releases?per_page=100&page={page}")
        matches.extend(r for r in records if r["tag_name"] == tag)
        if len(records) < 100:
            break
        page += 1
    vr.require(len(matches) <= 1 and all(r["draft"] for r in matches))
    return matches[0] if matches else None


def signing_key(tag, files):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    raw = os.environ.pop("EIR_RELEASE_SIGNING_KEY", "")
    vr.require(raw)
    key = load_pem_private_key(raw.encode(), password=None)
    numbers = key.public_key().public_numbers()
    vr.require(numbers.e == 65537 and numbers.n == vr.public_key(tag, files))
    return key


def publish(tag, sha, main, record, public):
    notes = f"Validated {tag} from {sha}. See release-evidence.json."
    attempt = int(os.environ["CANDIDATE_ATTEMPT"])
    writer = None
    if record:
        info, files = vr.verify_assets(record, tag, sha, True)
        vr.require(
            info["candidate"]["run_id"] == int(main) and info["candidate"]["attempt"] == attempt
        )
        vr.require(
            files
            == vr.frozen(
                tag, info["artifact_id"], info["release"]["run_id"], info["release"]["attempt"]
            )
        )
    else:
        env = os.environ
        run_id, number = int(env["VALIDATION_RUN"]), int(env["VALIDATION_ATTEMPT"])
        candidate = vr.verify_candidate(main, sha, attempt=attempt)
        run = vr._run(run_id, number)
        vr.require(run["id"] == run_id and run["conclusion"] == "success")
        pattern = rf"validate / verify {sha} [0-9a-f]{{64}} {main}-{attempt} ([1-9][0-9]*)"
        matches = [
            m[1] for job in vr.jobs_for(run_id, number) if (m := re.fullmatch(pattern, job["name"]))
        ]
        vr.require(len(matches) == 1)
        artifact = int(matches[0])
        files = vr.frozen(tag, artifact, run_id, number)
        writer = (int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"])
        info = vr.evidence(
            tag,
            sha,
            files,
            candidate,
            run_id,
            run["head_sha"],
            artifact,
            release_attempt=number,
            publication=dict(run_id=writer[0], attempt=writer[1]),
            writer=writer,
        )
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, data in (files | {vr.EVIDENCE: vr.canonical(info)}).items():
                p = Path(tmp) / name
                p.write_bytes(data)
                paths.append(str(p))
            gh("create", tag, *paths, "--draft", "--target", sha, "--title", tag, "--notes", notes)
        record = find_draft(tag)
        vr.require(record)
    vr.require(record["body"] == notes and record["name"] == tag)
    vr.require(vr.verify_assets(record, tag, sha, True, writer=writer) == (info, files))
    if public:
        key = signing_key(tag, files) if vr.signed_record_required(tag) else None
        gh("edit", tag, "--draft=false")
        live = vr.request("releases/tags/" + tag)
        vr.require(live["id"] == record["id"])
        vr.require(
            vr.verify_assets(live, tag, sha, writer=writer, before_seal=True) == (info, files)
        )
        if key:
            sealed = vr.sealed_record(info, live["published_at"], files, key)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / vr.SIGNED_RECORD
                path.write_bytes(sealed)
                gh("upload", tag, str(path))
            current = vr.request("releases/tags/" + tag)
            vr.require(current["id"] == record["id"])
            vr.require(vr.verify_assets(current, tag, sha, writer=writer) == (info, files))
    print(
        "Public release verified" if public else "Draft verified",
        tag,
        sha,
        info["manifest_sha256"],
        record["id"],
    )


def main():
    e = os.environ
    action = e.get("ACTION")
    vr.require(action in ("validate", "draft", "publish", "resume"))
    current, old = e.get("QUALITY_RUN_ID", ""), e.get("CANDIDATE_RUN", "")
    if current and old and current != old:
        raise ValueError("quality_run_id and candidate_run_id disagree")
    candidate = current or old
    if not re.fullmatch("[1-9][0-9]*", candidate):
        raise ValueError("A valid quality_run_id or candidate_run_id is required")
    for key, needed in (
        ("CANDIDATE_ATTEMPT", True),
        ("DRAFT_ID", action == "resume"),
        ("VALIDATION_RUN", action in ("draft", "publish")),
        ("VALIDATION_ATTEMPT", action in ("draft", "publish")),
    ):
        value = e.get(key, "")
        vr.require(re.fullmatch("[1-9][0-9]*", value) if needed else not value)
    args = (e["TAG"], e["TARGET"], candidate)
    preflight(*args, int(e["CANDIDATE_ATTEMPT"]))
    if e["PHASE"] == "plan":
        return
    vr.require(e["PHASE"] == "publish" and action != "validate")
    record = find_draft(args[0])
    vr.require((str(record["id"]) if record else "") == e.get("DRAFT_ID", ""))
    publish(*args, record, action in ("publish", "resume"))


if __name__ == "__main__":
    main()
