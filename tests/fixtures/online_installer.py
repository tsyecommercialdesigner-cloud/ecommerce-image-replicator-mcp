"""Exercise the actual Python bridge with fixture HTTPS responses and cached uv inputs."""

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "installer")]
import bootstrap as entry  # noqa: E402
import verify_release as vr  # noqa: E402


def main():
    _, launcher, dist, runtime, target, cache = sys.argv
    launcher, dist = Path(launcher), Path(dist)
    app = launcher.parent.parent / "app"
    assert list(launcher.parent.iterdir()) == [launcher]
    files = vr.local(dist)
    raw = (dist / vr.EVIDENCE).read_bytes()
    info = json.loads(raw)
    tag = info["tag"]
    embedded = dict(
        repository=vr.REPO,
        platform="windows-x86_64",
        tag=tag,
        target=target,
        packages=vr.manifest(tag, files)["packages"],
    )
    assert not (Path(os.environ["LOCALAPPDATA"]) / entry.PROJECT / "releases" / tag).exists()
    key = rsa.generate_private_key(65537, 3072)
    entry.HERE = app.parent / "payload"
    entry.HERE.mkdir()
    (entry.HERE / "verification.json").write_bytes(
        vr.canonical(dict(modulus=format(key.public_key().public_numbers().n, "x")))
    )
    shutil.copyfile(ROOT / "installer/v0.1.15.json", entry.HERE / "previous-v0.1.15.json")
    base = f"https://github.com/{vr.REPO}/releases/download/{tag}/"
    expected = {base + p["name"]: files[p["name"]] for p in embedded["packages"]}
    expected[base + vr.EVIDENCE] = raw
    expected[base + vr.SIGNED_RECORD] = vr.sealed_record(info, "2026-12-31T00:00:00Z", files, key)

    def response(url, timeout):
        stream = io.BytesIO(expected.pop(url))
        stream.url = url
        return stream

    run = subprocess.run

    def cached(*args, env, **kwargs):
        env.update(UV_OFFLINE="1", REPLICATOR_OFFLINE_CACHE=cache, UV_CACHE_DIR=cache)
        return run(*args, env=env, **kwargs)

    args = SimpleNamespace(launcher=launcher, mode="online", runtime_archive=Path(runtime))
    with (
        patch.object(entry.urllib.request, "urlopen", response),
        patch.object(subprocess, "run", cached),
        patch("builtins.input", side_effect=[str(app), "1", "", "", "", "YES"]),
    ):
        args.confirmation, pins = entry.confirmation(embedded, launcher, args.mode)
        result = entry.choose(args, pins)
        assert result and result["status"] == "succeeded", result
    assert not expected


if __name__ == "__main__":
    main()
