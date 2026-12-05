# HouseFinder Modules

Signed adapter modules for **HouseFinder — by Jonathan Giunta**.

This repository is the public update channel for HouseFinder's site adapters.
The installer ships a baseline set of adapters; the app can then check this
repository's latest release, verify the signature, and load newer adapters
without reinstalling the whole application.

It is designed to be hosted **for free** on GitHub:

- **GitHub Actions** builds and signs the release (free for public repos).
- **GitHub Releases** stores the module zips and the signed manifest
  (free, CDN-backed, stable `releases/latest/download/...` URLs).
- No server, database or paid service is required.

> **App-side note:** this repository contains the module packages, the signed
> manifest, the signing tooling and the release workflow. The HouseFinder
> client code that downloads/verifies/loads modules lives in the app repo
> (see `docs/APP_INTEGRATION.md` for the exact contract).

---

## Table of contents

1. [How it works](#how-it-works)
2. [Repository layout](#repository-layout)
3. [One-time setup](#one-time-setup)
4. [Publishing a release](#publishing-a-release)
5. [Local build and verification](#local-build-and-verification)
6. [Adding or updating a module](#adding-or-updating-a-module)
7. [Signing keys](#signing-keys)
8. [What the app downloads](#what-the-app-downloads)
9. [Security notes](#security-notes)
10. [Free hosting notes](#free-hosting-notes)

---

## How it works

```
GitHub Release (free)                         HouseFinder app
┌─────────────────────────────┐               ┌──────────────────────────┐
│ modules.json   (signed)     │  HTTPS        │ 1. fetch manifest        │
│ tecnorete-1.1.0.zip         │ ────────────► │ 2. verify Ed25519 sig    │
│ gabetti-1.0.3.zip           │               │ 3. download newer zips   │
│ SHA256SUMS                  │               │ 4. verify SHA-256        │
└─────────────────────────────┘               │ 5. extract to modules/   │
                                              │ 6. load; fallback if bad │
                                              └──────────────────────────┘
```

- The **manifest** lists every module version, its SHA-256, size and download
  URL, plus a list of revoked versions.
- The manifest is an **envelope**: the `payload` is signed with an Ed25519 key
  and the signature is stored in the same JSON file.
- The app embeds only the **public key**. The private key is never committed;
  it lives in the GitHub Actions secret `MODULE_SIGNING_KEY`.
- On failure the app keeps using the adapter bundled in the installer. A bad
  release can never brick the app.

The stable URL published by GitHub for the latest release is:

```
https://github.com/<OWNER>/<REPO>/releases/latest/download/modules.json
```

That is the URL the app should fetch.

---

## Repository layout

```
housefinder-modules/
├─ .github/workflows/
│  ├─ release.yml          # tag -> build, sign, publish GitHub Release
│  └─ validate.yml         # PR/push -> tests only
├─ docs/
│  ├─ APP_INTEGRATION.md   # client algorithm for the HouseFinder app
│  ├─ MANIFEST.md          # envelope + signing details
│  ├─ MODULE_FORMAT.md     # module.json + zip layout
│  └─ PUBLISHING.md        # release checklist
├─ keys/
│  └─ housefinder-modules.pub   # public key, safe to commit
├─ modules/
│  ├─ asteannunci/         # asteannunci.it
│  ├─ astegiudiziarie/     # astegiudiziarie.it
│  ├─ casa/                # casa.it
│  ├─ engelvoelkers/       # engelvoelkers.com
│  ├─ gabetti/             # gabetti.it
│  ├─ idealista/           # idealista.it
│  ├─ immobiliare/         # immobiliare.it (parser ready, site blocks bots)
│  ├─ portalevendite/      # pvp.giustizia.it
│  ├─ subito/              # subito.it
│  ├─ tecnorete/           # tecnorete.it
│  ├─ tempocasa/           # tempocasa.it (parser ready, Cloudflare)
│  └─ topcasa/             # topcasasrl.it
├─ schema/
│  ├─ module.schema.json
│  └─ modules.schema.json
├─ scripts/
│  ├─ build_release.py     # zips + signed manifest + SHA256SUMS
│  ├─ generate_keys.py     # create a new Ed25519 key pair
│  └─ verify_release.py    # verify signature, hashes and zip contents
├─ tests/
│  └─ test_release.py
├─ CHANGELOG.md
├─ LICENSE
├─ pyproject.toml
├─ revoked.json
├─ SECURITY.md
└─ README.md
```

`dist/` is generated locally and by CI; it is gitignored.

Each module folder contains `module.json`, `adapter.py` and `CHANGELOG.md`.

---

## One-time setup

### 1. Create the empty GitHub repository

Create a **public** repository named `housefinder-modules`
(or any name you prefer) on GitHub. Do **not** add a README there, because
this folder already contains one.

### 2. Push this folder

This folder is already a Git repository with an initial commit on `main`.
You only need to add the remote and push:

```powershell
git remote add origin https://github.com/<OWNER>/housefinder-modules.git
git push -u origin main
```

If you copied the files **without** the `.git` folder, initialize it first:

```powershell
git init -b main
git add .
git commit -m "Initial module repository"
git remote add origin https://github.com/<OWNER>/housefinder-modules.git
git push -u origin main
```

### 3. Add the signing secret

A key pair was generated for you:

- **Public key (committed):** `keys/housefinder-modules.pub`
- **Private key (NOT in this repo):** `$HOME\.housefinder\module-signing-key.txt`

Add the private key as a GitHub Actions secret:

```powershell
# Option A: GitHub CLI
gh secret set MODULE_SIGNING_KEY --body (Get-Content "$HOME\.housefinder\module-signing-key.txt" -Raw)

# Option B: GitHub web UI
# Settings -> Secrets and variables -> Actions -> New repository secret
# Name: MODULE_SIGNING_KEY
# Value: the base64 line from $HOME\.housefinder\module-signing-key.txt
```

The value is the **base64 seed** written by `generate_keys.py`. It is not the
file path and not the public key.

> Back the private key up in a password manager. If you lose it, you must
> generate a new pair and ship an app update with the new public key.
> Never commit it, paste it into an issue, or upload it to the repo.

### 4. Embed the public key in HouseFinder

Copy the contents of `keys/housefinder-modules.pub` into the app's update
client (for example a constant in `src/housefinder/updater.py`). The app uses
it to verify every manifest.

### 5. Point the app at the manifest

The default URL for the app is:

```
https://github.com/<OWNER>/<REPO>/releases/latest/download/modules.json
```

Replace `<OWNER>` and `<REPO>` with your values. Because the URL uses
`releases/latest/download`, it always points at the newest published release.

---

## Publishing a release

1. Bump the version in the module's `module.json` and update its
   `CHANGELOG.md`. Keep `api_version` unchanged unless the adapter API changed
   in a way that requires an app update.
2. Commit the change.
3. Create and push a tag:

```powershell
git add .
git commit -m "tecnorete 1.1.0: parse estate-card JSON"
git tag v1.1.0
git push origin main
git push origin v1.1.0
```

4. GitHub Actions (`.github/workflows/release.yml`) runs the tests, builds
   the zips, signs `modules.json`, verifies everything, and publishes a
   GitHub Release containing:

```
modules.json
SHA256SUMS
tecnorete-1.1.0.zip
```

5. Check the release page. The app can now update from:

```
https://github.com/<OWNER>/<REPO>/releases/latest/download/modules.json
```

You can also run the workflow manually (**Actions → Release modules → Run
workflow**) and provide a tag such as `v1.1.0`.

`docs/PUBLISHING.md` has the full checklist.

---

## Local build and verification

You need Python 3.10+ and `cryptography`:

```powershell
python -m pip install "cryptography>=42" pytest
```

Build a release locally (signed with your private key):

```powershell
python scripts/build_release.py `
  --out-dir dist `
  --channel stable `
  --tag v1.1.0 `
  --repo <OWNER>/housefinder-modules `
  --key-file "$HOME\.housefinder\module-signing-key.txt"
```

Verify the result:

```powershell
python scripts/verify_release.py dist/modules.json `
  --pubkey keys/housefinder-modules.pub `
  --dist-dir dist
```

Run the repo tests:

```powershell
python -m pytest
```

`dist/` is ignored by git. The CI release is the authoritative one.

---

## Adding or updating a module

1. Create `modules/<name>/`.
2. Add `module.json` (see `docs/MODULE_FORMAT.md`).
3. Add the entrypoint (`adapter.py` for `kind: "adapter"`, or `rules.json`
   for `kind: "rules"`).
4. Add a `CHANGELOG.md`.
5. Bump `version`, commit, tag and push.

Example `module.json`:

```json
{
  "name": "tecnorete",
  "version": "1.1.0",
  "kind": "adapter",
  "api_version": 1,
  "min_app_version": "1.0.0",
  "class_name": "TecnoreteAdapter",
  "entrypoint": "adapter.py",
  "description": "Tecnorete adapter - parses the 2026-12 estate-card JSON layout.",
  "notes": "Fixes 0 listings after the Tecnorete markup change."
}
```

Adapters must be **pure Python** (no compiled extensions) and may import only
the app-provided packages (`housefinder.*`, `bs4`, standard library). The zip
is extracted under the per-user modules directory and imported by the app.

---

## Signing keys

- Algorithm: **Ed25519** (`cryptography`).
- Private key format: base64 of the 32-byte seed.
- Public key format: base64 of the 32-byte public key.
- Signature covers the canonical payload:
  `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
- The manifest stores the signature base64 in `signature`.

Generate a new pair (only if rotating or starting over):

```powershell
python scripts/generate_keys.py `
  --public-out keys/housefinder-modules.pub `
  --private-out "$HOME\.housefinder\module-signing-key.txt"
```

Then update the GitHub secret and ship an app update containing the new
public key. Verify the fingerprint of the public key out-of-band.

---

## What the app downloads

Only these files, all from the latest release:

| Asset | Purpose |
|---|---|
| `modules.json` | Signed envelope with module versions, URLs, SHA-256 and revocations. |
| `<name>-<version>.zip` | One pure-Python module package per newer module. |
| `SHA256SUMS` | Human-readable checksums for manual verification. |

The app should download a zip only if it is newer than the installed/bundled
version, compatible (`api_version`, `min_app_version`) and not revoked.

---

## Security notes

- **The signature is the security boundary**, not the host. Public GitHub is
  fine because an attacker cannot forge the Ed25519 signature.
- Keep `MODULE_SIGNING_KEY` only in GitHub Actions secrets. Protect the GitHub
  account with 2FA and branch protection.
- The private key file that was generated for you is **outside this repo**.
  Move it to a password manager and delete the local copy when done.
- Modules are code. Review every change before tagging; CI runs the repo tests
  but cannot prove an adapter works against a live site.
- A revoked version (`revoked.json`) is ignored by the app even if it is still
  listed.
- If the key is compromised: rotate the key, publish a new app build with the
  new public key, and revoke all modules signed with the old key.

---

## Free hosting notes

GitHub's free tier is sufficient for this project:

| Feature | Free plan use |
|---|---|
| Public repository | Yes |
| GitHub Actions | Free minutes for public repos; this workflow takes seconds. |
| GitHub Releases | Free; assets up to ~2 GB each; CDN-backed downloads. |
| `releases/latest/download/...` | Stable URL, no API token required. |
| Bandwidth | No hard SLA, but module zips are only a few KB. |

If GitHub is unreachable in some regions, put **jsDelivr** or **Cloudflare**
in front later. The manifest format does not depend on GitHub.

---

## Links

- App repository: `https://github.com/<OWNER>/HouseFinder`
- Manifest format: `docs/MANIFEST.md`
- Module format: `docs/MODULE_FORMAT.md`
- App integration: `docs/APP_INTEGRATION.md`
- Release checklist: `docs/PUBLISHING.md`

---

MIT License — see `LICENSE`.
