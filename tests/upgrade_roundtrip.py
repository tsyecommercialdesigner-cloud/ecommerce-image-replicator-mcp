"""Opt-in release upgrade/rollback probe; all generated data stays inside .cache."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", help="Git ref to verify against --baseline, then roll back")
    parser.add_argument("--baseline", choices=TARGETS, default="v0.1.2")
    args = parser.parse_args()
    reports = ROOT / ".cache/validation"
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
    if not env.get("UV_OFFLINE"):
        env["UV_CACHE_DIR"] = str(temporary / "cache")
    env["PYTHONUTF8"] = "1"
    env["UV_LINK_MODE"] = "copy"

    def run(args, cwd=temporary):
        child = env.copy()
        result = subprocess.run(
            [str(a) for a in args],
            cwd=cwd,
            env=child,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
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
            raise RuntimeError(f"Step {len(logs)} failed with exit {result.returncode}")
        return result.stdout.strip()

    try:
        install, workspace = temporary / "installation", temporary / "workspace"
        workspace.mkdir()
        real = args.candidate and args.baseline in {
            "v0.1.7",
            "v0.1.8",
            "v0.1.9",
            "v0.1.10",
            "v0.1.11",
        }
        # Do not import a published target tag into candidate-only fixtures.
        clone_args = ["git", "clone", "--no-local", "--no-checkout"]
        if real:
            clone_args.append("--no-tags")
        run([*clone_args, ROOT, install])
        if real:
            run(["git", "fetch", "--no-tags", ROOT, "tag", args.baseline], install)
        probe = ROOT / "tests/fixtures/upgrade_probe.py"
        retained = []
        phases = (("seed", "v0.1.1"), ("upgrade", "v0.1.2"), ("rollback", "v0.1.1"))
        if args.candidate:
            candidate = run(["git", "rev-parse", f"{args.candidate}^{{commit}}"], install)
            report["candidate"] = candidate
            phases = (("seed", args.baseline), ("upgrade", candidate), ("rollback", args.baseline))
        if real:
            tools = temporary / "tools"
            run([*clone_args, ROOT, tools])
            run(["git", "switch", "--detach", candidate], tools)
            target = candidate_tag(run(["git", "show", candidate + ":pyproject.toml"], tools))
            run(["git", "fetch", "--no-tags", ROOT, "tag", args.baseline], tools)
            # Only this disposable tool commit substitutes the remote release lookup.
            api = tools / "scripts/verify_release.py"
            with api.open("a", encoding="utf8") as f:
                f.write(
                    "\ndef official(tag,sha):\n"
                    f"    require((tag,sha)==('{target}','{candidate}'))\n"
                )
            run(["git", "add", "scripts/verify_release.py"], tools)
            run(
                [
                    "git",
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=a@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "-qm",
                    "isolated release fixture",
                ],
                tools,
            )
            for clone in (install, tools):
                run(
                    [
                        "git",
                        "remote",
                        "set-url",
                        "origin",
                        "https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp",
                    ],
                    clone,
                )
                # Fixtures only: tag an unpublished candidate inside disposable clones.
                run(["git", "tag", target, candidate], clone)
        if real and args.baseline == "v0.1.11":
            fresh = temporary / "fresh"
            fresh.mkdir()

            def entry(op, *args):
                result = json.loads(
                    run(
                        [
                            "pwsh",
                            "-NoProfile",
                            "-NonInteractive",
                            "-File",
                            tools / f"scripts/{op}.ps1",
                            "-ProjectDir",
                            fresh,
                            *args,
                        ]
                    )
                )
                assert result["marker"].startswith(op.upper() + "_OK")
                return result

            entry("install", "-Tag", target, "-ExpectedCommit", candidate)
            assert entry("diagnose")["checks"]["protocol"] == "通过"
            (fresh / ".env").write_bytes(b"# retain")
            (fresh / ".replicator").mkdir()
            (fresh / ".replicator/state").write_bytes(b"local")
            (fresh / "user.txt").write_bytes(b"keep")
            (fresh / ".git" / "old-backup").write_bytes(b"restore")
            retained_files = [
                fresh / ".env",
                fresh / ".replicator",
                fresh / "user.txt",
                fresh / ".git" / "old-backup",
            ]
            inventory = snapshot(retained_files)
            assert entry("uninstall")["processes"]
            assert inventory == snapshot(retained_files)
            assert not (fresh / ".venv").exists() and not (fresh / "pyproject.toml").exists()
            assert (fresh / ".env").read_bytes() == b"# retain" and (
                fresh / ".replicator/state"
            ).read_bytes() == b"local"
            report["fresh_install_diagnose_uninstall"] = True
            # A second installation has no local business data. Displace the entire
            # checkout, including .git and the retained environment, before rollback.
            fresh = temporary / "empty-instance"
            run([*clone_args, ROOT, fresh])
            run(["git", "fetch", "--no-tags", ROOT, "tag", args.baseline], fresh)
            run(
                [
                    "git",
                    "remote",
                    "set-url",
                    "origin",
                    run(["git", "remote", "get-url", "origin"], tools),
                ],
                fresh,
            )
            run(["git", "switch", "--detach", args.baseline], fresh)
            run(["git", "tag", target, candidate], fresh)
            run(["uv", "sync", "--locked", "--no-dev", "--python", "3.12.14"], fresh)
            folder = temporary / "external"
            upgraded = entry(
                "upgrade",
                "-Tag",
                target,
                "-ExpectedCommit",
                candidate,
                "-BackupRoot",
                folder,
                "-NoWorkspace",
            )
            fresh.rename(temporary / "unavailable-root")
            restored = entry("rollback", "-Record", folder / upgraded["backup_id"] / "record.json")
            assert restored["backup_id"] == upgraded["backup_id"] and restored["rebuilt"]
            assert run(["git", "rev-parse", "HEAD"], fresh) == TARGETS[args.baseline]
            assert run(["git", "remote", "get-url", "origin"], fresh) == run(
                ["git", "remote", "get-url", "origin"], tools
            )
            report["missing_root"] = True
        record_path = None
        for phase, tag in phases:
            before = snapshot(retained)
            assert run(["git", "rev-parse", f"{tag}^{{commit}}"], install) == TARGETS.get(tag, tag)
            if real and phase != "seed":
                command = [
                    "pwsh",
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    tools / f"scripts/{phase}.ps1",
                    "-ProjectDir",
                    install,
                ]
                if phase == "upgrade":
                    command.extend(
                        [
                            "-Tag",
                            target,
                            "-ExpectedCommit",
                            candidate,
                            "-BackupRoot",
                            temporary / "safe copies",
                            "-Workspace",
                            workspace,
                        ]
                    )
                else:
                    command.extend(["-Record", record_path])
                    if args.baseline == "v0.1.8":
                        old_env = Path(json.loads(record_path.read_text("utf8"))["saved_env"])
                        assert old_env.resolve().is_relative_to(temporary.resolve())
                        old_env.rename(temporary / "unavailable")
                        report["missing_env"] = True
                if phase == "upgrade" and args.baseline == "v0.1.9":
                    command.append("-Overwrite")
                    (install / "README.md").write_bytes(b"staged\n")
                    run(["git", "add", "README.md"], install)
                    (install / "README.md").write_bytes(b"disk\r\n")
                    (install / "LICENSE").unlink()
                elif phase == "upgrade" and args.baseline == "v0.1.8":
                    command.append("-Overwrite:$false")
                out = run(command)
                report[phase + "_tool"] = json.loads(out.splitlines()[-1])
                result = report[phase + "_tool"]
                assert result["status"] == "passed" and out.count(phase.upper() + "_OK") == 1
                if phase == "upgrade":
                    record_path = temporary / "safe copies" / result["backup_id"] / "record.json"
                elif args.baseline == "v0.1.9":
                    assert result["backup_id"] == report["upgrade_tool"]["backup_id"]
                    assert run(["git", "show", ":README.md"], install) == "staged"
                    assert (install / "README.md").read_bytes() == b"disk\r\n" and not (
                        install / "LICENSE"
                    ).exists()
                assert run(["git", "rev-parse", "HEAD"], install) == TARGETS.get(tag, tag)
            else:
                run(["git", "switch", "--detach", "--no-overwrite-ignore", tag], install)
                run(["uv", "sync", "--locked", "--no-dev", "--python", "3.12"], install)
            assert snapshot(retained) == before, "Upgrade changed retained files or ACLs"
            private = install / ".env"
            if phase == "seed":
                private.write_text(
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
            if real and phase == "upgrade":
                receipt = workspace / "new pending receipt"
                receipt.write_bytes(b"pending")
                retained.append(receipt)
            if real and phase == "rollback":
                assert receipt.read_bytes() == b"pending"
                record = json.loads(record_path.read_text("utf8"))
                assert record["stage"] == "rolled_back"
                assert "new pending receipt" in record["rollback_files"][str(workspace)]
                report["new_receipt_preserved"] = True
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
