#!/usr/bin/env python3
"""Generate an Ed25519 key pair for signing HouseFinder module manifests.

The private key is written outside the repository by default. The public key
is meant to be committed and embedded in the HouseFinder app.

Usage:
    python scripts/generate_keys.py \
        --public-out keys/housefinder-modules.pub \
        --private-out ~/.housefinder/module-signing-key.txt
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--public-out",
        default=str(ROOT / "keys" / "housefinder-modules.pub"),
    )
    parser.add_argument(
        "--private-out",
        default=str(Path.home() / ".housefinder" / "module-signing-key.txt"),
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    public_path = Path(args.public_out)
    private_path = Path(args.private_out)

    for path in (public_path, private_path):
        if path.exists() and not args.force:
            raise SystemExit(
                f"Refusing to overwrite existing file: {path} (use --force)"
            )

    private_key = Ed25519PrivateKey.generate()
    private_raw = private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    private_b64 = base64.b64encode(private_raw).decode("ascii")
    public_b64 = base64.b64encode(public_raw).decode("ascii")

    public_path.parent.mkdir(parents=True, exist_ok=True)
    private_path.parent.mkdir(parents=True, exist_ok=True)

    public_path.write_text(public_b64 + "\n", encoding="utf-8")
    private_path.write_text(
        "# HouseFinder module signing key (Ed25519, base64 seed).\n"
        "# NEVER commit this file. Add its base64 value to the GitHub Actions\n"
        "# secret MODULE_SIGNING_KEY, then keep a backup in a password manager.\n"
        f"{private_b64}\n",
        encoding="utf-8",
    )

    fingerprint = hashlib.sha256(public_raw).hexdigest()
    print(f"Public key:  {public_path}")
    print(f"Private key: {private_path}")
    print(f"Fingerprint: {fingerprint}")
    print()
    print("Next steps:")
    print("  1. Commit the public key (it is safe to publish).")
    print("  2. Add the private key as the MODULE_SIGNING_KEY GitHub secret:")
    print("       gh secret set MODULE_SIGNING_KEY --body (Get-Content "
          f"'{private_path}' -Raw)")
    print("  3. Back the private key up and delete local copies when done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
