# Module format

A module is a folder under `modules/<name>/` that is packaged into a
deterministic zip. The zip root contains the files directly (there is no
extra top-level directory).

```
tecnorete-1.1.0.zip
├─ module.json
├─ adapter.py
└─ CHANGELOG.md
```

## `module.json`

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

Required fields: `name`, `version`, `kind`, `api_version`, `min_app_version`,
`entrypoint`.

| Field | Notes |
|---|---|
| `name` | Lowercase, matches the folder name. |
| `version` | `MAJOR.MINOR.PATCH` (optional pre-release suffix). |
| `kind` | `adapter` for Python code, `rules` for JSON rules. |
| `api_version` | Adapter API implemented by the app. |
| `min_app_version` | Oldest HouseFinder release that can load it. |
| `class_name` | Required for adapters; the class the app instantiates. |
| `entrypoint` | `adapter.py` for adapters, `rules.json` for rules. |
| `description` / `notes` | Shown in the in-app update list. |

The official schema is `schema/module.schema.json`.

## Adapter modules (`kind: "adapter"`)

- Must be **pure Python**. Do not ship compiled extensions (`.pyd`, `.so`).
- May import only:
  - the standard library;
  - packages already bundled with HouseFinder (`bs4`, `lxml`, …);
  - the stable HouseFinder API (`housefinder.adapters.base`,
    `housefinder.config`, `housefinder.models`).
- Must define the class named by `class_name`, subclassing `BaseAdapter`.
- Must implement `build_search_url()` and `parse_html()` at minimum.
- Keep global state out of the module; the app may load it more than once.
- Do not perform network I/O at import time.

Current API version: **1**.

Stable imports:

```python
from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing
```

## Rules modules (`kind: "rules"`)

A rules module is data, not code. It is useful for sites whose changes are
only selectors/URL patterns. `entrypoint` points to a JSON file.

Rules modules are optional; adapter modules are the primary format today.
The rules format will be documented here when the client-side rules engine
lands. Use `kind: "adapter"` until then.

## Versioning

- `MAJOR`: incompatible change to the adapter's behaviour or output fields.
- `MINOR`: new site coverage or parser improvement.
- `PATCH`: fix selectors/regexes without changing the adapter contract.
- `api_version` changes only when the app-side adapter API changes.
- `min_app_version` protects users on older app builds.

## Packaging rules

- Zips are built by `scripts/build_release.py`, not by hand.
- Timestamps are fixed and files are sorted, so the same input produces the
  same SHA-256.
- `__pycache__`, `*.pyc`, `.pytest_cache`, `.git`, logs and temp files are
  excluded automatically.
- The manifest hash/size refers to the **zip**, not the extracted files.

## Testing a module

The module repo CI validates structure, signing and hashes. Functional tests
against saved fixtures live in the HouseFinder app repo (they need the app's
`BaseAdapter` and test fixtures). Before tagging a module:

1. Copy the adapter into the app and run its adapter tests.
2. Run a live check if the site is reachable.
3. Bump the module version and changelog.
4. Tag and let CI publish.
