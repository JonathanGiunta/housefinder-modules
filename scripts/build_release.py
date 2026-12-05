#!/usr/bin/env python3
"""Build HouseFinder module release artifacts.

Creates one deterministic zip per module, a signed ``modules.json`` envelope
and a ``SHA256SUMS`` file.

Usage:
    python scripts/build_release.py \
        --out-dir dist \
        --tag v1.1.0 \
        --repo OWNER/housefinder-modules \
        --key-file ~/.housefinder/module-signing-key.txt

The signing key can also be supplied through the MODULE_SIGNING_KEY
environment variable (base64 of the Ed25519 32-byte seed).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODULES_DIR = ROOT / "modules"
DEFAULT_REVOKED = ROOT / "revoked.json"

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
MIN_APP_RE = re.compile(r"^\d+\.\d+\.\d+$")

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".git", ".github"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".pyd", ".log", ".tmp"}
EXCLUDE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}

FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def canonical_bytes(payload: dict) -> bytes:
    """Canonical JSON used for signing and verification."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_signing_key(key_file: str | None) -> Ed25519PrivateKey:
    if key_file:
        try:
            text = Path(key_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemExit(f"Could not read signing key file: {exc}") from exc
    else:
        text = os.environ.get("MODULE_SIGNING_KEY", "")

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not lines:
        raise SystemExit(
            "No signing key found. Pass --key-file or set MODULE_SIGNING_KEY "
            "(base64 of the Ed25519 seed)."
        )

    try:
        raw = base64.b64decode("".join(lines), validate=True)
    except Exception as exc:
        raise SystemExit(f"Signing key is not valid base64: {exc}") from exc

    if len(raw) != 32:
        raise SystemExit(
            f"Signing key must decode to 32 bytes (got {len(raw)}). "
            "Use scripts/generate_keys.py to create one."
        )
    return Ed25519PrivateKey.from_private_bytes(raw)


def validate_module(module_dir: Path) -> dict:
    manifest_path = module_dir / "module.json"
    if not manifest_path.is_file():
        raise SystemExit(f"{module_dir}: missing module.json")

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{manifest_path}: invalid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise SystemExit(f"{manifest_path}: expected a JSON object")

    required = [
        "name",
        "version",
        "kind",
        "api_version",
        "min_app_version",
        "entrypoint",
    ]
    for field in required:
        if field not in data:
            raise SystemExit(f"{manifest_path}: missing required field {field!r}")

    name = str(data["name"])
    version = str(data["version"])
    kind = str(data["kind"])
    entrypoint = str(data["entrypoint"])

    if not NAME_RE.match(name):
        raise SystemExit(f"{manifest_path}: invalid name {name!r}")
    if name != module_dir.name:
        raise SystemExit(
            f"{manifest_path}: name {name!r} does not match folder {module_dir.name!r}"
        )
    if not VERSION_RE.match(version):
        raise SystemExit(f"{manifest_path}: invalid version {version!r}")
    if not isinstance(data["api_version"], int) or data["api_version"] < 1:
        raise SystemExit(f"{manifest_path}: api_version must be a positive integer")
    if not MIN_APP_RE.match(str(data["min_app_version"])):
        raise SystemExit(
            f"{manifest_path}: min_app_version must look like 1.0.0"
        )
    if kind not in {"adapter", "rules"}:
        raise SystemExit(f"{manifest_path}: kind must be 'adapter' or 'rules'")

    if kind == "adapter":
        if not data.get("class_name"):
            raise SystemExit(f"{manifest_path}: adapter modules need class_name")
        if not entrypoint.endswith(".py"):
            raise SystemExit(f"{manifest_path}: adapter entrypoint must be a .py file")
    else:
        if not entrypoint.endswith(".json"):
            raise SystemExit(f"{manifest_path}: rules entrypoint must be a .json file")

    if not (module_dir / entrypoint).is_file():
        raise SystemExit(f"{module_dir}: entrypoint {entrypoint!r} does not exist")

    return data


def iter_module_files(module_dir: Path):
    for path in sorted(module_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(module_dir)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() in EXCLUDE_SUFFIXES:
            continue
        if path.name in EXCLUDE_NAMES:
            continue
        yield path, rel.as_posix()


def build_zip(module_dir: Path, out_path: Path) -> None:
    """Build a deterministic zip (fixed timestamps, sorted entries)."""
    with zipfile.ZipFile(
        out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as zf:
        for path, arcname in iter_module_files(module_dir):
            info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # Unix, so permissions are stable
            zf.writestr(info, path.read_bytes(), compresslevel=9)


def load_revoked(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise SystemExit(f"{path}: expected a JSON array of strings")
    return sorted(set(data))


def download_url(repo: str, tag: str, filename: str, base_url: str | None) -> str:
    if base_url:
        return f"{base_url.rstrip('/')}/{filename}"
    return f"https://github.com/{repo}/releases/download/{tag}/{filename}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules-dir", default=str(DEFAULT_MODULES_DIR))
    parser.add_argument("--out-dir", default=str(ROOT / "dist"))
    parser.add_argument("--channel", default="stable", choices=["stable", "beta"])
    parser.add_argument("--tag", default=os.environ.get("GITHUB_REF_NAME", "v0.0.0"))
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", "YOUR_GITHUB_USER/housefinder-modules"),
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Override the release asset base URL (useful for local previews).",
    )
    parser.add_argument("--key-file", default=None)
    parser.add_argument("--revoked-file", default=str(DEFAULT_REVOKED))
    args = parser.parse_args(argv)

    modules_dir = Path(args.modules_dir)
    out_dir = Path(args.out_dir)
    if not modules_dir.is_dir():
        raise SystemExit(f"Modules directory not found: {modules_dir}")

    key = read_signing_key(args.key_file)
    module_dirs = sorted(
        path
        for path in modules_dir.iterdir()
        if path.is_dir() and not path.name.startswith(".")
    )
    if not module_dirs:
        raise SystemExit(f"No modules found in {modules_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    seen_names: set[str] = set()
    seen_files: set[str] = set()

    for module_dir in module_dirs:
        data = validate_module(module_dir)
        name = str(data["name"])
        version = str(data["version"])
        if name in seen_names:
            raise SystemExit(f"Duplicate module name: {name}")
        seen_names.add(name)

        zip_name = f"{name}-{version}.zip"
        if zip_name in seen_files:
            raise SystemExit(f"Duplicate module archive name: {zip_name}")
        seen_files.add(zip_name)

        zip_path = out_dir / zip_name
        build_zip(module_dir, zip_path)

        entry = {
            "name": name,
            "version": version,
            "kind": str(data["kind"]),
            "api_version": int(data["api_version"]),
            "min_app_version": str(data["min_app_version"]),
            "url": download_url(args.repo, args.tag, zip_name, args.base_url),
            "sha256": sha256_file(zip_path),
            "size": zip_path.stat().st_size,
        }
        for optional in ("class_name", "description", "notes"):
            if data.get(optional):
                entry[optional] = str(data[optional])
        entries.append(entry)

    entries.sort(key=lambda item: item["name"])
    revoked = load_revoked(Path(args.revoked_file))

    payload = {
        "schema": 1,
        "channel": args.channel,
        "generated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "modules": entries,
        "revoked": revoked,
    }
    signature = key.sign(canonical_bytes(payload))
    envelope = {
        "schema": 1,
        "payload": payload,
        "signature": base64.b64encode(signature).decode("ascii"),
    }

    manifest_path = out_dir / "modules.json"
    manifest_path.write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    sums_path = out_dir / "SHA256SUMS"
    sums_lines = [
        f"{sha256_file(path)}  {path.name}"
        for path in sorted(out_dir.glob("*.zip"))
    ]
    sums_lines.append(f"{sha256_file(manifest_path)}  {manifest_path.name}")
    sums_path.write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

    print(f"Built {len(entries)} module(s) for {args.repo} @ {args.tag}")
    for entry, module_dir in zip(entries, module_dirs):
        print(
            f"  {entry['name']} {entry['version']} -> "
            f"{entry['url']} ({entry['size']} bytes)"
        )
    print(f"Manifest: {manifest_path}")
    print(f"Sums:     {sums_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
