"""Event and tree based CI scope; no provider calls."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
SHELLS = {"powershell", "bash", "zsh"}


def code_blocks(text: str) -> list[tuple[str, str, int]]:
    """Return language, body and opening line for the supported Markdown fences."""
    return [
        (m[1].strip(), m[2], 1 + text.count("\n", 0, m.start()))
        for m in re.finditer(r"(?ms)^ {0,3}```([^\n]*)\n(.*?)^ {0,3}```[ \t]*$", text)
    ]


def changed(base, head="HEAD"):
    if not re.fullmatch("(?:[0-9a-f]{40}|[0-9a-f]{64})", base) or not int(base, 16):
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


def manual_facts_only(before, after):
    """An operational change needs the regular layer, even in a manual-only PR."""

    def normalize(text):
        version = re.search(r"\bv(\d+\.\d+\.\d+)\b", text.partition("\n")[0])
        commit = re.search(r"(?m)^\$ExpectedCommit = '([a-f0-9]{40})'$", text)
        if not version or not commit:
            return None
        return text.replace(commit[1], "<commit>").replace(version[1], "<version>")

    original = normalize(before)
    return original is not None and original == normalize(after)


def docs_only(paths, base=None):
    if not paths or not set(paths) <= DOCS:
        return False
    try:
        for name in ("scripts/check_manual.py", "scripts/check_secrets.py", "tests/test_manual.py"):
            if not (ROOT / name).is_file() or not (ROOT / name).stat().st_size:
                return False
        for path in paths:
            doc = ROOT / path
            if doc.is_symlink() or not doc.is_file():
                return False
            text = doc.read_text("utf8")
            blocks = code_blocks(text)
            languages = {lang for lang, _, _ in blocks}
            if path == "MANUAL.md":
                if not {"powershell", "json", "toml", "yaml"} <= languages:
                    return False
                if base and (
                    paths != ["MANUAL.md"]
                    or not manual_facts_only(git("show", base + ":MANUAL.md"), text.strip())
                ):
                    return False
            if path == "README.md" and (
                "powershell" not in languages or "scripts/check.py" not in text
            ):
                return False
            if (
                not text.strip()
                or text.startswith("---")
                or len(blocks) * 2 != len(re.findall(r"(?m)^ {0,3}(?:```|~~~)", text))
                or not languages <= SHELLS | {"json", "toml", "yaml", "text"}
            ):
                return False
        return True
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return False


def plan(event, payload, ref, head):
    if (
        not re.fullmatch("(?:[0-9a-f]{40}|[0-9a-f]{64})", head)
        or not int(head, 16)
        or head != git("rev-parse", "HEAD")
    ):
        raise ValueError("Wrong checkout")
    if event == "pull_request":
        pr = payload["pull_request"]
        target = pr["base"]["ref"]
        base = pr["base"]["sha"]
        if target == "main" and pr["head"]["ref"] != "dev":
            raise ValueError("Only dev can enter main")
        if ref != f"refs/pull/{payload['number']}/merge" or git(
            "show", "-s", "--format=%P", "HEAD"
        ).split() != [base, pr["head"]["sha"]]:
            raise ValueError("Wrong PR merge inputs")
    elif event == "merge_group":
        group = payload["merge_group"]
        target = group["base_ref"].removeprefix("refs/heads/")
        base = group["base_sha"]
        if (
            group["base_ref"] != "refs/heads/" + target
            or head != group["head_sha"]
            or ref != group["head_ref"]
        ):
            raise ValueError("Wrong merge group")
    else:
        raise ValueError("Unsupported event")
    if (
        len(base) != len(head)
        or target not in ("dev", "main")
        or not re.fullmatch("[a-f0-9]+", base)
        or not int(base, 16)
    ):
        raise ValueError("Unknown candidate")
    paths = changed(base, head)
    docs = docs_only(paths, base)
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


def check_toolchain(home, uv, run_cmd):
    # setup-uv may omit the Windows executable suffix in its uv-path output.
    if os.name == "nt" and uv.name.lower() == "uv":
        uv = uv.with_suffix(".exe")
    if Path(shutil.which("uv") or "").resolve() != uv.resolve() or run_cmd(uv, "--version").split()[
        :2
    ] != ["uv", "0.12.23"]:
        raise ValueError("Unexpected uv source or version")
    run_cmd(uv, "python", "install", "3.12.14", "--no-bin")
    run_cmd(uv, "sync", "--locked", "--managed-python", "--python", "3.12.14", "--no-dev")
    exe = home / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    base = Path(
        run_cmd(
            exe,
            "-I",
            "-c",
            "import sys; assert sys.implementation.name=='cpython' "
            "and sys.version_info[:3]==(3,12,14); print(sys.base_prefix)",
        )
    )
    if not base.resolve().is_relative_to((home / "managed").resolve()):
        raise ValueError("Unmanaged base interpreter")
    print(
        "setup-uv",
        uv.name,
        "0.12.23",
        sys.platform,
        "managed",
        base.name,
        git("rev-parse", "HEAD:uv.lock"),
    )
    run_cmd(uv, "pip", "check", "--python", exe)
    print(run_cmd(exe, "-I", ROOT / "scripts/smoke.py", "--project-root", ROOT))


def isolated_install():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        env = dict(
            os.environ,
            UV_PYTHON_INSTALL_DIR=str(home / "managed"),
            UV_CACHE_DIR=str(home / "cache"),
            UV_PROJECT_ENVIRONMENT=str(home / "env"),
        )
        env.pop("VIRTUAL_ENV", None)

        def invoke(*args):
            return subprocess.check_output(args, cwd=ROOT, env=env, timeout=300, text=True).strip()

        check_toolchain(home, Path(env["SETUP_UV"]), invoke)


def candidate_plan(p, payload):
    import verify_release as vr

    # Use merge parents as queue member identities. Do not infer PRs from branch names.
    parents = git(
        "rev-list", "--first-parent", "--parents", p["base"] + ".." + p["head"]
    ).splitlines()
    source = []
    previous = p["base"]
    for row in reversed(parents):
        parts = row.split()
        if len(parts) != 3 or parts[1] != previous:
            raise ValueError("Unconfirmed merge inputs")
        previous = parts[0]
        source.append(parts[2])
    if (
        not source
        or previous != p["head"]
        or any(not vr.oid(s, len(p["head"])) for s in source)
        or (p["event"] == "pull_request" and source != [p["pr_head"]])
    ):
        raise ValueError("Missing merge inputs")
    return dict(
        branch=p["level"],
        scope=p["scope"],
        base=p["base"],
        sources=source,
        head=p["head"],
        pr=payload.get("number"),
        event=p["event"],
        inputs=vr.build_inputs(git("rev-parse", "HEAD^{tree}")),
    )


def main():
    import verify_release as vr

    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf8"))
    p = plan(
        os.environ["GITHUB_EVENT_NAME"],
        payload,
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
    data = vr.canonical(candidate_plan(p, payload))
    p["digest"] = vr.digest(data)
    if sys.argv[1:] == ["--confirm"]:
        if (p["level"], p["scope"], p["digest"]) != tuple(
            os.environ[k] for k in ("LEVEL", "SCOPE", "CANDIDATE_DIGEST")
        ):
            raise ValueError("Candidate plan mismatch")
        return
    Path("candidate.json").write_bytes(data)
    print(json.dumps(p))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        for k in ("level", "scope", "head", "reason", "digest"):
            print(k + "=" + p[k], file=out)
        print("base=" + p["base"], file=out)


if __name__ == "__main__":
    isolated_install() if sys.argv[1:] == ["--toolchain"] else main()
