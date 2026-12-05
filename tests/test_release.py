"""End-to-end tests for the module release tooling."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "scripts" / "build_release.py"
VERIFY = ROOT / "scripts" / "verify_release.py"


def make_keypair(tmp_path: Path) -> tuple[str, Path]:
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    (tmp_path / "pubkey.txt").write_text(
        base64.b64encode(public).decode("ascii") + "\n", encoding="utf-8"
    )
    return base64.b64encode(seed).decode("ascii"), tmp_path / "pubkey.txt"


def env_with_key(seed_b64: str) -> dict[str, str]:
    env = os.environ.copy()
    env["MODULE_SIGNING_KEY"] = seed_b64
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def build(tmp_path: Path, seed_b64: str, out_name: str = "dist") -> Path:
    out_dir = tmp_path / out_name
    result = run(
        [
            sys.executable,
            str(BUILD),
            "--modules-dir",
            str(ROOT / "modules"),
            "--out-dir",
            str(out_dir),
            "--tag",
            "v1.1.0",
            "--repo",
            "test/housefinder-modules",
        ],
        env_with_key(seed_b64),
    )
    assert result.returncode == 0, result.stderr + result.stdout
    return out_dir


def test_build_and_verify(tmp_path):
    seed, pubkey = make_keypair(tmp_path)
    out_dir = build(tmp_path, seed)

    manifest_path = out_dir / "modules.json"
    assert manifest_path.is_file()
    assert (out_dir / "SHA256SUMS").is_file()

    envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert envelope["schema"] == 1
    assert envelope["payload"]["channel"] == "stable"
    modules = envelope["payload"]["modules"]
    expected_names = {
        path.name for path in (ROOT / "modules").iterdir() if path.is_dir()
    }
    assert {item["name"] for item in modules} == expected_names
    entry = next(item for item in modules if item["name"] == "tecnorete")
    assert entry["version"] == "1.1.0"
    assert entry["url"].endswith("/tecnorete-1.1.0.zip")
    assert entry["url"].startswith(
        "https://github.com/test/housefinder-modules/releases/download/v1.1.0/"
    )

    result = run(
        [
            sys.executable,
            str(VERIFY),
            str(manifest_path),
            "--pubkey",
            str(pubkey),
            "--dist-dir",
            str(out_dir),
        ],
        os.environ.copy(),
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "signature and hashes verified" in result.stdout

    zip_path = out_dir / "tecnorete-1.1.0.zip"
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert "module.json" in names
        assert "adapter.py" in names
        module_data = json.loads(zf.read("module.json").decode("utf-8"))
        assert module_data["class_name"] == "TecnoreteAdapter"


def test_deterministic_zip(tmp_path):
    seed, _ = make_keypair(tmp_path)
    first = build(tmp_path, seed, "dist1")
    second = build(tmp_path, seed, "dist2")

    import hashlib

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    assert digest(first / "tecnorete-1.1.0.zip") == digest(
        second / "tecnorete-1.1.0.zip"
    )


def test_tampered_manifest_is_rejected(tmp_path):
    seed, pubkey = make_keypair(tmp_path)
    out_dir = build(tmp_path, seed)
    manifest_path = out_dir / "modules.json"

    envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    envelope["payload"]["modules"][0]["version"] = "9.9.9"
    manifest_path.write_text(json.dumps(envelope), encoding="utf-8")

    result = run(
        [
            sys.executable,
            str(VERIFY),
            str(manifest_path),
            "--pubkey",
            str(pubkey),
            "--dist-dir",
            str(out_dir),
        ],
        os.environ.copy(),
    )
    assert result.returncode != 0
    assert "signature" in (result.stderr + result.stdout).lower()


def test_every_module_is_packaged(tmp_path):
    seed, _ = make_keypair(tmp_path)
    out_dir = build(tmp_path, seed)

    envelope = json.loads((out_dir / "modules.json").read_text(encoding="utf-8"))
    entries = envelope["payload"]["modules"]
    assert entries

    for entry in entries:
        archive = out_dir / f"{entry['name']}-{entry['version']}.zip"
        assert archive.is_file(), archive
        with zipfile.ZipFile(archive) as zf:
            assert "module.json" in zf.namelist()
            assert "adapter.py" in zf.namelist()
            module_data = json.loads(zf.read("module.json").decode("utf-8"))
            assert module_data["name"] == entry["name"]
            assert module_data["version"] == entry["version"]


def test_missing_archive_is_rejected(tmp_path):
    seed, pubkey = make_keypair(tmp_path)
    out_dir = build(tmp_path, seed)
    (out_dir / "tecnorete-1.1.0.zip").unlink()

    result = run(
        [
            sys.executable,
            str(VERIFY),
            str(out_dir / "modules.json"),
            "--pubkey",
            str(pubkey),
            "--dist-dir",
            str(out_dir),
        ],
        os.environ.copy(),
    )
    assert result.returncode != 0
    assert "archive not found" in (result.stderr + result.stdout)
