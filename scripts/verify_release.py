#!/usr/bin/env python3
"""Verify a HouseFinder module release.

Checks the Ed25519 signature, the SHA-256 of every archive and the contents of
each zip against the signed manifest.

Usage:
    python scripts/verify_release.py dist/modules.json \
        --pubkey keys/housefinder-modules.pub \
        --dist-dir dist
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PUBKEY = ROOT / "keys" / "housefinder-modules.pub"

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def canonical_bytes(payload: dict) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_public_key(path: Path) -> Ed25519PublicKey:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"Could not read public key: {exc}") from exc
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not lines:
        raise SystemExit(f"Public key file is empty: {path}")
    try:
        raw = base64.b64decode("".join(lines), validate=True)
    except Exception as exc:
        raise SystemExit(f"Public key is not valid base64: {exc}") from exc
    if len(raw) != 32:
        raise SystemExit(
            f"Public key must decode to 32 bytes (got {len(raw)}): {path}"
        )
    return Ed25519PublicKey.from_public_bytes(raw)


def fail(message: str) -> None:
    raise SystemExit(f"VERIFY FAILED: {message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="Path to modules.json")
    parser.add_argument("--pubkey", default=str(DEFAULT_PUBKEY))
    parser.add_argument(
        "--dist-dir",
        default=None,
        help="Directory containing the module zips (default: manifest folder).",
    )
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest)
    dist_dir = Path(args.dist_dir) if args.dist_dir else manifest_path.parent

    try:
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read manifest: {exc}")

    if not isinstance(envelope, dict):
        fail("manifest must be a JSON object")
    if envelope.get("schema") != 1:
        fail("unsupported manifest schema")

    payload = envelope.get("payload")
    signature_text = envelope.get("signature")
    if not isinstance(payload, dict):
        fail("manifest payload is missing or invalid")
    if not isinstance(signature_text, str) or not signature_text:
        fail("manifest signature is missing")

    public_key = load_public_key(Path(args.pubkey))
    try:
        signature = base64.b64decode(signature_text, validate=True)
    except Exception as exc:
        fail(f"signature is not valid base64: {exc}")
    try:
        public_key.verify(signature, canonical_bytes(payload))
    except InvalidSignature:
        fail("Ed25519 signature does not match the payload")

    if payload.get("schema") != 1:
        fail("unsupported payload schema")

    modules = payload.get("modules")
    if not isinstance(modules, list) or not modules:
        fail("payload.modules must be a non-empty array")

    revoked = payload.get("revoked", [])
    if not isinstance(revoked, list) or not all(isinstance(item, str) for item in revoked):
        fail("payload.revoked must be an array of strings")

    seen: set[str] = set()
    for entry in modules:
        if not isinstance(entry, dict):
            fail("module entry is not an object")

        name = entry.get("name")
        version = entry.get("version")
        url = entry.get("url")
        expected_hash = entry.get("sha256")
        expected_size = entry.get("size")

        if not isinstance(name, str) or not name:
            fail("module entry has no name")
        if name in seen:
            fail(f"duplicate module name: {name}")
        seen.add(name)

        if not isinstance(version, str) or not version:
            fail(f"{name}: missing version")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            fail(f"{name}: invalid download URL")
        if not isinstance(expected_hash, str) or not SHA256_RE.match(expected_hash):
            fail(f"{name}: invalid sha256")
        if not isinstance(expected_size, int) or expected_size < 0:
            fail(f"{name}: invalid size")

        zip_path = dist_dir / f"{name}-{version}.zip"
        if not zip_path.is_file():
            fail(f"{name}: archive not found: {zip_path}")

        actual_hash = sha256_file(zip_path)
        if actual_hash != expected_hash:
            fail(f"{name}: sha256 mismatch")
        if zip_path.stat().st_size != expected_size:
            fail(f"{name}: size mismatch")

        if not zipfile.is_zipfile(zip_path):
            fail(f"{name}: not a valid zip archive")

        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            if "module.json" not in names:
                fail(f"{name}: archive has no module.json")
            try:
                module_data = json.loads(zf.read("module.json").decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                fail(f"{name}: module.json is invalid: {exc}")
            if module_data.get("name") != name:
                fail(f"{name}: module.json name mismatch")
            if module_data.get("version") != version:
                fail(f"{name}: module.json version mismatch")
            entrypoint = module_data.get("entrypoint")
            if not isinstance(entrypoint, str) or entrypoint not in names:
                fail(f"{name}: entrypoint {entrypoint!r} missing from archive")

        if f"{name}-{version}" in revoked:
            print(f"  note: {name} {version} is listed as revoked")

    manifest_hash = sha256_file(manifest_path)
    print(f"OK: {len(modules)} module(s), signature and hashes verified")
    print(f"    manifest: {manifest_path}")
    print(f"    sha256:   {manifest_hash}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
