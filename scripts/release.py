"""Only the protected release job can write. Never run a downloaded package here."""

import os
import subprocess
import tempfile
import tomllib
from pathlib import Path

import verify_release as vr


def git(*args):
    return subprocess.check_output(["git", *args]).decode().strip()


def preflight(tag, sha, main):
    vr.require(vr.evidence_format(tag, sha) == 2)
    vr.require(
        os.environ["GITHUB_REPOSITORY"] == vr.REPO
        and os.environ["GITHUB_REF"] == "refs/heads/main"
        and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    )
    git("merge-base", "--is-ancestor", sha, "HEAD")
    project = tomllib.loads(git("show", sha + ":pyproject.toml"))["project"]
    lock = tomllib.loads(git("show", sha + ":uv.lock"))
    vr.require(
        project["name"] == vr.PACKAGE
        and "v" + project["version"] == tag
        and [p["version"] for p in lock["package"] if p["name"] == vr.PACKAGE] == [tag[1:]]
    )
    if not os.getenv("DRAFT_ID"):
        vr.verify_candidate(main, sha)
    # On resume the protected job verifies the original plan from the draft.
    existing = vr.request("git/ref/tags/" + tag, missing=True)
    if existing:
        vr.require(vr.request("commits/" + tag)["sha"] == sha)
    record = vr.request("releases/tags/" + tag, missing=True)
    if record:
        vr.require(record["draft"])
    return record


def gh(*args):
    subprocess.run(["gh", "release", *args, "--repo", vr.REPO], check=True, timeout=180)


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


def publish(tag, sha, main, record, public):
    notes = f"Validated {tag} from {sha}. See release-evidence.json."
    # Only a newly created release can be checked inside its own unfinished run.
    publishing = None
    if record:
        info, files = vr.verify_assets(record, tag, sha, True)
        vr.require(info["candidate"]["run_id"] == int(main))
        vr.require(
            files
            == vr.frozen(
                tag, info["artifact_id"], info["release"]["run_id"], info["release"]["attempt"]
            )
        )
    else:
        env = os.environ
        publishing = (int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"]))
        files = vr.frozen(tag, env["ARTIFACT"], env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"])
        info = vr.evidence(
            tag,
            sha,
            files,
            vr.verify_candidate(main, sha),
            env["GITHUB_RUN_ID"],
            env["GITHUB_SHA"],
            env["ARTIFACT"],
            publishing=publishing,
        )
        vr.require(info["release"]["attempt"] == int(env["GITHUB_RUN_ATTEMPT"]))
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
    vr.require(vr.verify_assets(record, tag, sha, True, publishing=publishing) == (info, files))
    if public:
        gh("edit", tag, "--draft=false")
        vr.require(
            vr.verify_assets(vr.request("releases/tags/" + tag), tag, sha, publishing=publishing)
            == (info, files)
        )
    print(
        "Public release verified" if public else "Draft verified",
        tag,
        sha,
        info["manifest_sha256"],
        record["id"],
    )


def main():
    e = os.environ
    args = (e["TAG"], e["TARGET"], e["CANDIDATE_RUN"])
    preflight(*args)
    draft_id = e.get("DRAFT_ID", "")
    vr.require(not draft_id or int(draft_id) > 0)
    if e["PHASE"] == "plan":
        with open(e["GITHUB_OUTPUT"], "a") as f:
            print("resume=" + str(bool(draft_id)).lower(), file=f)
    else:
        record = find_draft(args[0])
        vr.require((str(record["id"]) if record else "") == draft_id)
        vr.require(e["PHASE"] == "publish" and str(bool(record)).lower() == e["RESUME"])
        publish(*args, record, e["PUBLIC"] == "true")


if __name__ == "__main__":
    main()
