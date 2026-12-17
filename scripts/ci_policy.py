"""Event and tree based CI scope; no provider calls."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT


def bash_path() -> str:
    """Use Git for Windows Bash from cmd, bin or the MSYS mingw64/bin layout."""
    if os.name != "nt":
        return "bash"
    git_exe = shutil.which("git")
    if git_exe:
        folder = Path(git_exe).parent
        for root in (folder.parent, folder.parent.parent):
            bash = root / "bin/bash.exe"
            if bash.is_file():
                return str(bash)
    raise FileNotFoundError("Git for Windows Bash not found")


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd or CHECKOUT, timeout=120).decode().strip()


def git(*args):
    return run("git", *args)


DOCS = {"README.md", "MANUAL.md"}


def changed(base, head="HEAD"):
    if not re.fullmatch("[0-9a-f]{40}", base) or base == "0" * 40:
        return []
    try:
        data = subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "-z", base, head, "--"],
            cwd=CHECKOUT,
            timeout=60,
        )
        if not data.endswith(bytes([0])):
            return []
        return data.decode().split(chr(0))[:-1]
    except (subprocess.SubprocessError, UnicodeError, OSError):
        return []


def plan(event, payload, ref, head):
    if not re.fullmatch("[0-9a-f]{40}", head) or head != git("rev-parse", "HEAD"):
        raise ValueError("Wrong checkout")
    if event == "push" and ref in {"refs/heads/dev", "refs/heads/main"}:
        target = ref.split("/")[-1]
        base = payload.get("before") or ""
        expected = payload["after"]
    elif event == "pull_request" and payload["pull_request"]["base"]["ref"] == "main":
        target = "main"
        pr = payload["pull_request"]
        base = pr["base"]["sha"]
        # The opened webhook can precede creation of the synthetic merge commit.
        # Verify the actual merge ref and both inputs, independent of that snapshot.
        if ref != f"refs/pull/{payload['number']}/merge" or git(
            "show", "-s", "--format=%P", "HEAD"
        ).split() != [base, pr["head"]["sha"]]:
            raise ValueError("Wrong PR merge inputs")
        expected = head
    elif event == "merge_group" and payload["merge_group"]["base_ref"] == "refs/heads/main":
        target = "main"
        base = payload["merge_group"].get("base_sha") or ""
        expected = payload["merge_group"]["head_sha"]
    else:
        raise ValueError("Unsupported event")
    if head != expected:
        raise ValueError("Wrong checkout")
    paths = changed(base, head)
    validator = ROOT / "scripts/check_manual.py"
    docs = bool(paths and set(paths) <= DOCS and validator.is_file() and validator.stat().st_size)
    return dict(
        level=target,
        base=base,
        head=head,
        event=event,
        pr_head=payload.get("pull_request", {}).get("head", {}).get("sha"),
        scope="docs" if docs else "regular",
        reason="allowlisted" if docs else "mixed or incomplete diff",
        required=["windows", "linux"] if target == "main" else ["windows"],
    )


def main():
    p = plan(
        os.environ["GITHUB_EVENT_NAME"],
        json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf8")),
        os.environ["GITHUB_REF"],
        os.environ["GITHUB_SHA"],
    )
    p["url"] = (
        os.getenv("GITHUB_SERVER_URL", "")
        + "/"
        + os.getenv("GITHUB_REPOSITORY", "")
        + "/actions/runs/"
        + os.getenv("GITHUB_RUN_ID", "")
    )
    print(json.dumps(p))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        for k in ("level", "scope", "head", "reason"):
            print(k + "=" + p[k], file=out)
        print("base=" + (p["base"] if re.fullmatch("[0-9a-f]{40}", p["base"]) else ""), file=out)


if __name__ == "__main__":
    main()
