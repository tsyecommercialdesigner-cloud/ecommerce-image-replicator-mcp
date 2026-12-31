"""Opt-in release upgrade/rollback probe; all generated data stays inside .cache."""

import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = "v0.1.15"
OLDER = "v0.1.14"
CROSS = "package-" + PREVIOUS
WINDOWS_BASELINES = (
    PREVIOUS,
    CROSS,
    OLDER,
    "package-" + OLDER,
    "v0.1.13",
    "v0.1.12",
    "v0.1.7",
    "v0.1.8",
    "v0.1.9",
    "v0.1.10",
    "v0.1.11",
    "package",
)
TARGETS = {
    PREVIOUS: "f071500a3bdc7698e78f0dfd1680af26f163c8f6",
    OLDER: "23db390215679d615adb6685834c6b4dad9ace51",
    "v0.1.13": "2596b76605d7dc190064d36a86ef45c2e7e96127",
    "v0.1.12": "aeaf8605df10fcab3120b237ee423f59934116bd",
    "v0.1.11": "8d63383d87fb224fcfce98e51eb7853dea9cfee2",
    "v0.1.10": "54c3dd1cb6c0ea5806cfc4ac8fc66d8fd2777538",
    "v0.1.9": "2d7c1bca7bd875c256ad21335e7f9f57fc89f6f5",
    "v0.1.8": "4fc5cd50f3100727be0a56031892ee78e17a356b",
    "v0.1.1": "c85f396c559411a68bdd5a2cba4bbbe858ab3245",
    "v0.1.2": "036ef5e3246ce32f23ddd8138284fc1d18f357ed",
    "v0.1.3": "f437164d10a8a7dd7fd21bd85ee1deccf7b4533e",
    "v0.1.4": "a77ed089de3031cbefdbd235608b6631a95d3e40",
    "v0.1.5": "b1c1bd1bcdba05ec50ec5e33a83797c90ec5751f",
    "v0.1.7": "88ef28e76bdcd2cf7f3738e25e157ff7841a6cb3",
    "v0.1.6": "1459ebd0e4b63de6bc5a75e41458846f7e6dce83",
}


def acl(path):
    if os.name != "nt":
        return str(path.stat().st_mode)
    import win32security

    flags = (
        win32security.OWNER_SECURITY_INFORMATION
        | win32security.GROUP_SECURITY_INFORMATION
        | win32security.DACL_SECURITY_INFORMATION
    )
    descriptor = win32security.GetFileSecurity(str(path), flags)
    return win32security.ConvertSecurityDescriptorToStringSecurityDescriptor(descriptor, 1, flags)


def snapshot(paths):
    result = {}
    for root in paths:
        for path in [root, *sorted(root.rglob("*"))] if root.is_dir() else [root]:
            result[str(path)] = {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
                "acl": acl(path),
            }
    return result


def candidate_tag(project_toml):
    return "v" + tomllib.loads(project_toml)["project"]["version"]


def candidate_materials(dist, pins, sha):
    vr = runpy.run_path(str(ROOT / "scripts/verify_release.py"))
    files = vr["local"](dist)
    (wheel,) = dist.glob("*.whl")
    tag = "v" + wheel.name.split("-")[1]
    packages = vr["manifest"](tag, files)
    info = dict(
        format=3,
        repository=vr["REPO"],
        tag=tag,
        target=sha,
        version=tag[1:],
        candidate=dict(run_id=1, attempt=1),
        release=dict(run_id=2, attempt=1),
        publication=dict(run_id=3, attempt=1),
        **(packages if isinstance(packages, dict) else dict(packages=packages)),
        manifest_sha256=vr["digest"](vr["canonical"](packages)),
    )
    (dist / vr["EVIDENCE"]).write_bytes(vr["canonical"](info))
    record = vr["member_record"](
        info, "isolated candidate", vr["bootstrap_hash"](files), vr["managed"](files)
    )
    pins.write_bytes(vr["canonical"](record))
    return tag


def monitored_entry(run, command, env, counts):
    # A local rejecting proxy counts attempted API calls, including failed CONNECTs.
    class Reject(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            host = self.path.split(":")[0]
            key = "github" if host == "api.github.com" else "other"
            counts[key] += 1
            self.send_error(429)

        do_GET = do_POST = do_CONNECT

    with ThreadingHTTPServer(("127.0.0.1", 0), Reject) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        previous = env.copy()
        proxy = f"http://127.0.0.1:{server.server_port}"
        worker.start()
        try:
            env.update(
                HTTP_PROXY=proxy,
                HTTPS_PROXY=proxy,
                ALL_PROXY=proxy,
                NO_PROXY="localhost,127.0.0.1,::1",
            )
            result = run(command)
        finally:
            env.clear()
            env.update(previous)
            server.shutdown()
            worker.join()
    assert counts == {"github": 0, "other": 0}
    return result


def offline_entry(run, command, env, report, mode, op):
    previous = env.copy()
    env.update(UV_OFFLINE="1", REPLICATOR_OFFLINE_CACHE=env["UV_CACHE_DIR"])
    counts = {"github": 0, "other": 0}
    report["observations"][f"{mode}/{op}"] = counts
    try:
        return monitored_entry(run, command, env, counts)
    finally:
        env.clear()
        env.update(previous)
        for key in counts:
            report["proxy_attempts"][key] += counts[key]


def previous_materials(folder, target, local=None, baseline=PREVIOUS):
    vr = runpy.run_path(str(ROOT / "scripts/verify_release.py"))
    assert vr["installer_required"](target)
    pins = ROOT / "installer" / f"{baseline}.json"
    data = json.loads(pins.read_bytes())
    folder.mkdir()
    for item in [*data["packages"], dict(name=vr["EVIDENCE"], sha256=data["evidence_sha256"])]:
        name = item["name"]
        assert Path(name).name == name
        dest = folder / name
        url = f"https://github.com/{vr['REPO']}/releases/download/{baseline}/{name}"
        if local:
            shutil.copyfile(local / name, dest)
        else:
            subprocess.run(
                ["curl.exe", "-q", "-fsSL", "--retry", "2", "--max-time", "240", "-o", dest, url],
                check=True,
            )
        assert vr["digest"](dest.read_bytes()) == item["sha256"]
    vr["verify_local"](baseline, TARGETS[baseline], pins, folder)
    return pins


def windows_matrix(args, temporary, env, run, report):
    dist = temporary / "files"
    dist.mkdir()
    for path in args.dist.iterdir():
        if path.name.endswith((".whl", ".tar.gz", ".zip", ".exe")):
            shutil.copyfile(path, dist / path.name)
    pins = temporary / "pins.json"
    tools = temporary / "tools"
    tag = candidate_materials(dist, pins, args.candidate)
    cross = args.baseline.startswith("package-")
    baseline = args.baseline.removeprefix("package-")
    package = cross or args.baseline == "package"
    if cross:
        old = temporary / "old"
        previous = previous_materials(old, tag, args.previous_files, baseline)
        entry_exe = next(dist.glob("*.exe"))
        runtime = next((ROOT / ".cache/installer-input").glob("python-*-embed-amd64.zip"))
        shutil.copyfile(runtime, temporary / runtime.name)
        env["LOCALAPPDATA"] = str(temporary / "user")
        trusted = Path(env["LOCALAPPDATA"]) / "ecommerce-image-replicator-mcp/releases" / tag
        assert not trusted.exists()
    env.update(GIT_TERMINAL_PROMPT="0", UV_PYTHON_DOWNLOADS="never")
    for key in list(env):
        if key.startswith(("GH_", "GITHUB_")):
            env.pop(key)
    # Warm only the isolated dependency cache before monitoring member commands.
    if env.get("UV_OFFLINE") != "1":
        with zipfile.ZipFile(next(dist.glob("*.zip"))) as z:
            uv = z.extract("private/uv/uv.exe", temporary)
        for bundle in [dist, old] if cross else [dist]:
            warm = temporary / ("warm-" + bundle.name)
            warm.mkdir()
            with zipfile.ZipFile(next(bundle.glob("*.zip"))) as z:
                for name in ("pyproject.toml", "uv.lock"):
                    z.extract(name, warm)
            run(
                [
                    uv,
                    "sync",
                    "--no-config",
                    "--locked",
                    "--no-dev",
                    "--no-install-project",
                    "--python",
                    "3.12.14",
                ],
                warm,
            )
    if cross:
        shutil.copytree(env["UV_CACHE_DIR"], temporary / "cache")
    report["observations"] = {}
    report["modes"] = {}
    counts = report["proxy_attempts"] = {"github": 0, "other": 0}
    report["scope"] = "proxy-aware children only, no system packet capture"
    for mode in ("default", "overwrite"):
        case = temporary / mode
        case.mkdir()
        app, workspace = case / "app", case / "work"
        workspace.mkdir()
        backup = case / "backup"

        def entry(op, *options, app=app, mode=mode):
            command = [
                "pwsh",
                "-NoProfile",
                "-File",
                ROOT / "scripts/start_windows.ps1",
                "-Pins",
                previous if cross else pins,
                "-Files",
                old if cross else dist,
                "-Tools",
                tools,
                "-Action",
                op,
                "-ProjectDir",
                app,
                *options,
            ]
            result = offline_entry(run, command, env, report, mode, op)
            return json.loads(result.splitlines()[-1])

        target = ["-Tag", tag, "-ExpectedCommit", args.candidate]
        if cross:
            entry("install", "-Tag", baseline, "-ExpectedCommit", TARGETS[baseline])
            original = (app / ".eir-install.json").read_bytes()
            assert json.loads(original)["commit"] == TARGETS[baseline]
        elif package:
            entry("install", *target)
        else:
            run(["git", "clone", "--no-local", "--no-checkout", ROOT, app])
            run(["git", "switch", "--detach", args.baseline], app)
            assert run(["git", "rev-parse", "HEAD"], app) == TARGETS[args.baseline]
            run(
                [
                    "git",
                    "remote",
                    "set-url",
                    "origin",
                    "https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp",
                ],
                app,
            )
            run(["uv", "sync", "--locked", "--no-dev", "--python", "3.12.14"], app)
        config = app / ".env"
        config.write_text(
            "ZHENZHEN_IMAGE_API_KEY=fixture-not-a-real-key\n"
            "ZHENZHEN_GEMINILLM_API_KEY=fixture-not-a-real-key\n"
            "ZHENZHEN_GPTIMAGEGEN_API_KEY=fixture-not-a-real-key\n"
        )
        python = app / ".venv/Scripts/python.exe"
        probe = ROOT / "tests/fixtures/upgrade_probe.py"

        probe_args = [app, workspace, case, "--stable-entry"]
        run([python, probe, "seed", *probe_args])
        entry("diagnose")
        if mode == "overwrite" and not package:
            (app / "README.md").write_bytes(b"index\n")
            run(["git", "add", "README.md"], app)
            (app / "README.md").write_bytes(b"disk\n")
            (app / "LICENSE").unlink()
        saved = snapshot([config, workspace])
        if cross:
            online = baseline == PREVIOUS and mode == "default"
            driver = [sys.executable, ROOT / "tests/fixtures/installer_console.py"]
            if online:
                launcher = case / "download" / entry_exe.name
                launcher.parent.mkdir()
                assert not trusted.exists()
                command = [
                    sys.executable,
                    ROOT / "tests/fixtures/online_installer.py",
                    launcher,
                    dist,
                    runtime,
                    args.candidate,
                    temporary / "cache",
                ]
            else:
                launcher = temporary / entry_exe.name
                trusted.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(pins, trusted / "release.json")
                command = [
                    *driver,
                    launcher,
                    app,
                    "1",
                    "",
                    "",
                    "OVERWRITE" if mode == "overwrite" else "",
                    "YES",
                ]
            shutil.copyfile(entry_exe, launcher)
            offline_entry(run, command, env, report, mode, "upgrade")
            if online:
                assert not trusted.exists()
                report["online_fixture"] = "signed simulated responses, cached dependencies"
            launcher.unlink()
            (home,) = case.glob(".eir-*/" + tag)
            if online:
                offline_entry(
                    run,
                    [*driver, home / "Maintenance.exe", "1", "YES"],
                    env,
                    report,
                    mode,
                    "verify",
                )
            (record,) = (home / "backups").glob("replicator-*/record.json")
            state = json.loads(record.read_bytes())
            assert state["source"] == TARGETS[baseline] and state["stage"] == "complete"
            assert list(map(Path, state["workspaces"])) == [workspace]
            assert json.loads((app / ".eir-install.json").read_bytes())["version"] == tag[1:]
            result = state
        else:
            result = entry(
                "upgrade",
                *target,
                "-BackupRoot",
                backup,
                "-Workspace",
                workspace,
                *(["-Overwrite"] if mode == "overwrite" else []),
            )
        assert snapshot([config, workspace]) == saved
        assert result["target"] == args.candidate
        run([python, probe, "upgrade", *probe_args])
        (workspace / "new pending receipt").write_text("pending")
        saved = snapshot([config, workspace])
        if not cross:
            record = backup / result["backup_id"] / "record.json"
        if mode == "overwrite":
            (record.parent / "original/.venv/Scripts/python.exe").rename(case / "unavailable")
        python.unlink()
        saved_env = env.copy()
        env.update(UV_OFFLINE="1", UV_CACHE_DIR=str(case / "empty"))
        if cross:
            offline_entry(
                run,
                [*driver, home / "Maintenance.exe", "3", "1", "YES"],
                env,
                report,
                mode,
                "rollback",
            )
            row = json.loads(record.read_bytes())
            assert row["stage"] == "rolled_back" and row["last_completed"] == 8
            assert (app / ".eir-install.json").read_bytes() == original
            restored = dict(marker=row["stage"])
        else:
            restored = entry("rollback", "-Record", record)
            assert restored["rebuilt"] == (mode == "overwrite")
        assert snapshot([config, workspace]) == saved
        if not package:
            assert run(["git", "rev-parse", "HEAD"], app) == TARGETS[args.baseline]
            if mode == "overwrite":
                assert run(["git", "show", ":README.md"], app) == "index"
                assert (app / "README.md").read_bytes() == b"disk\n" and not (
                    app / "LICENSE"
                ).exists()
        run([python, probe, "rollback", *probe_args])
        if package:
            entry("uninstall")
            assert config.exists() and not python.exists()
        env.clear()
        env.update(saved_env)
        report["modes"][mode] = {
            "source": args.baseline,
            "rollback": restored["marker"],
            "status": "passed",
        }
    required = {"diagnose", "upgrade", "rollback"}
    if package:
        required.update({"install", "uninstall"})
    expected = {f"{mode}/{op}" for mode in ("default", "overwrite") for op in required}
    if args.baseline == CROSS:
        assert report["online_fixture"]
        expected.add("default/verify")
    assert set(report["observations"]) == expected
    assert not any(counts.values())
    report.update(status="passed", candidate=args.candidate, rest_attempts=0, graphql_attempts=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", help="Git ref to verify against --baseline, then roll back")
    parser.add_argument(
        "--baseline", choices=[*TARGETS, "package", CROSS, "package-" + OLDER], default="v0.1.2"
    )
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--previous-files", type=Path)
    args = parser.parse_args()
    if args.dist and (not args.candidate or args.baseline not in WINDOWS_BASELINES):
        parser.error("Specify supported Windows baseline and candidate")
    reports = Path(os.getenv("CHECK_REPORTS", ROOT / ".cache/validation"))
    reports.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="upgrade-", dir=ROOT / ".cache"))
    logs = []
    report = {
        "status": "failed",
        "targets": TARGETS,
        "platform": os.name,
        "real_provider_requests": 0,
    }
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    for key in list(env):
        if "API_KEY" in key or key.startswith("GIT_"):
            env.pop(key)
    if not env.get("UV_OFFLINE") or not env.get("UV_CACHE_DIR"):
        env["UV_CACHE_DIR"] = str(temporary / "warm-cache")
    env["PYTHONUTF8"] = "1"
    env["UV_LINK_MODE"] = "copy"

    def run(args, cwd=temporary):
        child = env.copy()
        answers = None
        if len(args) > 2 and Path(args[1]).name == "installer_console.py":
            answers = json.dumps(list(map(str, args[3:])))
            args = args[:3]
        result = subprocess.run(
            [str(a) for a in args],
            cwd=cwd,
            env=child,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            input=answers,
            timeout=480,
        )
        logs.append(
            {
                "program": Path(args[0]).name,
                "exit": result.returncode,
            }
        )
        if result.returncode:
            if args[0] == "pwsh":
                for line in result.stderr.splitlines():
                    if line.startswith("{"):
                        try:
                            failure = json.loads(line)
                        except ValueError:
                            continue
                        print(failure.get("stage"), failure.get("code"), failure.get("switched"))
            if args[0] != "pwsh":
                print("isolated probe:", result.stderr.splitlines()[-4:])
            raise RuntimeError(f"Step {len(logs)} failed with exit {result.returncode}")
        return result.stdout.strip()

    try:
        if args.dist:
            windows_matrix(args, temporary, env, run, report)
            print(json.dumps(report))
            return
        install, workspace = temporary / "installation", temporary / "workspace"
        workspace.mkdir()
        if (
            args.baseline in ("package", CROSS, "package-" + OLDER)
            or args.candidate
            and args.baseline in WINDOWS_BASELINES
        ):
            parser.error("Windows candidate migration requires --dist and --candidate")
        run(["git", "clone", "--no-local", "--no-checkout", ROOT, install])
        probe = ROOT / "tests/fixtures/upgrade_probe.py"
        retained = []
        phases = (("seed", "v0.1.1"), ("upgrade", "v0.1.2"), ("rollback", "v0.1.1"))
        if args.candidate:
            candidate = run(["git", "rev-parse", f"{args.candidate}^{{commit}}"], install)
            report["candidate"] = candidate
            phases = (("seed", args.baseline), ("upgrade", candidate), ("rollback", args.baseline))
        for phase, tag in phases:
            before = snapshot(retained)
            assert run(["git", "rev-parse", f"{tag}^{{commit}}"], install) == TARGETS.get(tag, tag)
            run(["git", "switch", "--detach", "--no-overwrite-ignore", tag], install)
            run(["uv", "sync", "--locked", "--no-dev", "--python", "3.12"], install)
            assert snapshot(retained) == before, "Upgrade changed retained files or ACLs"
            private = install / ".env"
            if phase == "seed":
                private.write_text(
                    "ZHENZHEN_IMAGE_API_KEY=fixture-not-a-real-key\n"
                    "ZHENZHEN_GEMINILLM_API_KEY=fixture-not-a-real-key\n"
                    "ZHENZHEN_GPTIMAGEGEN_API_KEY=fixture-not-a-real-key\n"
                )
            python = install / (
                ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
            )
            result = json.loads(run([python, probe, phase, install, workspace, temporary]))
            report[phase] = result
            if phase == "seed":
                retained = [private, workspace]
                original_env = snapshot([private])
                original_artifacts = snapshot([workspace / "artifacts"])
            else:
                assert snapshot([private]) == original_env
                current = snapshot([workspace / "artifacts"])
                assert all(current[k] == v for k, v in original_artifacts.items())
            if phase == "upgrade":
                retained.append(install / ".replicator")
        report.update(
            status="passed",
            retained_bytes_and_acls=True,
            pending_receipt_resumed_without_resubmission=True,
            published_tags_unchanged=True,
        )
    finally:
        assert temporary.resolve().is_relative_to((ROOT / ".cache").resolve())

        # Git's read-only object files need their writable bit restored on Windows.
        def writable_retry(function, path, exc):
            os.chmod(path, 0o700)
            function(path)

        shutil.rmtree(temporary, onexc=writable_retry)
        report["temporary_removed"] = not temporary.exists()
        (reports / f"upgrade-preservation-{args.baseline}.json").write_text(
            json.dumps(report, indent=2)
        )
        (reports / "upgrade-preservation.json").write_text(json.dumps(report, indent=2))
        (reports / "upgrade-preservation-log.json").write_text(json.dumps(logs, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
