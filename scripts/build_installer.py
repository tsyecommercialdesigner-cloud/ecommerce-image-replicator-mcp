"""Build the project entry from reviewed local inputs only."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

import verify_release as vr
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "installer"
CONTRACT = ROOT / "openspec/specs/windows-installer"
ISCC = "e0f9f1dc32032650c6629f6dee41eb6d20ba140e4e3c07c25d8a24f9ba781644"
VERSION = "3.14.11"
RUNTIME = f"python-{VERSION}-embed-amd64.zip"
SIZE = 12663205
SHA = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def configuration(path=SOURCE / "installer.toml"):
    config = tomllib.loads(path.read_text("utf-8"))
    schema = json.loads((CONTRACT / "installer.schema.json").read_bytes())
    Draft202012Validator(schema).validate(config)
    expected = {
        "schema_version": "1.1",
        "project": dict(type="mcp-server", id=vr.PACKAGE, name="电商竞品图复刻 MCP"),
        "installer": dict(
            framework="inno-setup", compiler_version="7.1.1", architecture="x64", scope="user"
        ),
        "distribution": dict(modes=["online", "offline"], repository=vr.REPO),
        "runtime": dict(kind="python", version="3.12.14", provision="self-contained"),
        "maintenance": dict(
            level=3,
            independent=True,
            adapter=vr.PACKAGE,
            migration=False,
            preserve=["config", "history", "outputs"],
        ),
    }
    for field, value in expected.items():
        if config.get(field) != value:
            raise ValueError(f"installer.toml {field} 与项目契约不符")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(compiler, runtime, pins, files, output, previous=None, *, target=None):
    configuration()
    vr.require(sha(compiler) == ISCC)
    vr.require(runtime.name == RUNTIME and runtime.stat().st_size == SIZE and sha(runtime) == SHA)
    with zipfile.ZipFile(runtime) as z:
        names = z.namelist()
        vr.require({"python.exe", "LICENSE.txt", "python314._pth"} <= set(names))
        vr.require(len(set(names)) == len(names) and not z.testzip())
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
    tag = "v" + version
    if target is not None:
        vr.identity(tag, target)
        vr.require(pins is None and len(target) == 40)
        record = dict(
            repository=vr.REPO,
            platform="windows-x86_64",
            tag=tag,
            target=target,
            packages=vr.packages(tag, vr.local(files)),
        )
    else:
        record = json.loads(pins.read_bytes())
        vr.require(
            not vr.installer_required(tag) and record["tag"] == tag and record["format"] == 3
        )
        vr.verify_local(tag, record["target"], pins, files)
    content = {"release.json": record, "runtime.json": dict(name=RUNTIME, sha256=SHA)}
    if target and vr.signed_record_required(tag):
        modulus = os.environ.get("EIR_RELEASE_MODULUS", "")
        vr.require(vr.public_key(tag, vr.local(files)) == vr.signing_modulus(modulus))
        content["verification.json"] = {"modulus": modulus}
    for source in previous if isinstance(previous, tuple) else (previous,):
        if source is None:
            continue
        prior = json.loads(source.read_bytes())
        vr.require(prior["published"] and prior["repository"] == vr.REPO)
        vr.require(prior["platform"] == record["platform"] and prior["format"] == 3)
        vr.require(vr.evidence_format(prior["tag"], prior["target"]) == 3)
        vr.require(
            tuple(map(int, prior["tag"][1:].split("."))) < tuple(map(int, version.split(".")))
        )
        content["previous-" + prior["tag"] + ".json"] = prior
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as work:
        payload = Path(work) / "maintenance.zip"
        with zipfile.ZipFile(payload, "x", zipfile.ZIP_DEFLATED) as z:
            z.write(SOURCE / "bootstrap.py", "bootstrap.py")
            for name, value in content.items():
                z.writestr(name, vr.canonical(value))
        with zipfile.ZipFile(payload) as z:
            vr.require(set(z.namelist()) == {*content, "bootstrap.py"} and not z.testzip())
        subprocess.run(
            [
                compiler,
                "/Q",
                f"/O{output}",
                f"/DEntryVersion={version}",
                f"/DPayloadSource={payload}",
                f"/DPayloadSHA256={sha(payload)}",
                f"/DRuntimeVersion={VERSION}",
                f"/DRuntimeLength={SIZE}",
                f"/DRuntimeSHA256={SHA}",
                SOURCE / "project.iss",
            ],
            check=True,
        )
    exe = output / f"{vr.PACKAGE}-{version}-win-x64.exe"
    vr.require(exe.stat().st_size > 0)
    print(exe.name, exe.stat().st_size, sha(exe))
    return exe


def ci(stage, compiler, runtime, output):
    tag = "v" + tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
    if stage == "build":
        vr.require(tag == os.environ["TAG"] and vr.installer_required(tag))
        build(
            compiler,
            runtime,
            None,
            ROOT / "dist",
            output,
            (SOURCE / "v0.1.14.json", SOURCE / "v0.1.15.json"),
            target=os.environ["TARGET"],
        )
        return
    # Compile the real bridge with disposable inert assets, never upload this probe.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        files = Path(tmp)
        prefix = vr.PACKAGE.replace("-", "_") + "-" + tag[1:]
        for name in (prefix + ".tar.gz", prefix + "-py3-none-any.whl", vr.windows_name(tag)):
            (files / name).write_bytes(b"probe")
        if vr.signed_record_required(tag):
            # The probe has no usable signing identity or release artifacts.
            os.environ["EIR_RELEASE_MODULUS"] = "f" * 768
            with zipfile.ZipFile(files / vr.windows_name(tag), "w") as z:
                z.writestr("release-key.txt", os.environ["EIR_RELEASE_MODULUS"])
        exe = build(compiler, runtime, None, files, output, target="1" * 40)
        shutil.copyfile(runtime, output / runtime.name)
        env = dict(os.environ, LOCALAPPDATA=str(files))
        result = subprocess.run(
            [
                exe,
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/LOG=" + str(files / "probe.log"),
            ],
            env=env,
            timeout=90,
        )
        log = (
            (files / "probe.log").read_bytes().replace(b"\0", b"").decode("utf-8", errors="ignore")
        )
        vr.require(result.returncode != 0 and "bootstrap.py" in log and "python.exe" in log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("probe", "build"))
    for name in ("compiler", "runtime", "pins", "files", "output", "previous"):
        parser.add_argument(
            "--" + name, type=Path, required=name not in ("pins", "previous", "files")
        )
    if sys.platform != "win32":
        parser.error("Windows x64 required")
    args = parser.parse_args()
    if args.stage:
        ci(args.stage, args.compiler.absolute(), args.runtime.absolute(), args.output.absolute())
    elif args.pins and args.files:
        del args.stage
        build(**{k: v.absolute() if v else None for k, v in vars(args).items()})
    else:
        parser.error("--pins and --files required")
