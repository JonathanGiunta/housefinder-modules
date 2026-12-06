# App integration contract

This document describes what HouseFinder needs to implement to consume this
repository. The app-side code is **not** part of this repo; it lives in the
HouseFinder source tree.

## Endpoint

```
https://github.com/<OWNER>/<REPO>/releases/latest/download/modules.json
```

No API token, no GitHub account, no rate-limit concerns for normal use.

## Embedded key

Copy `keys/housefinder-modules.pub` into the app as a constant. It is the
base64 of a 32-byte Ed25519 public key. Never fetch the key at runtime.

## Algorithm

```
on startup (background) or on "Check for updates":
    manifest = cached_manifest or None
    try:
        response = GET manifest_url (timeout 5-10s, If-None-Match)
        if response is 304:
            use cached manifest
        elif response is 200 and size < 1 MB:
            envelope = parse JSON
            payload = envelope.payload
            verify_ed25519(embedded_pubkey, canonical(payload), envelope.signature)
            validate schema and module entries
            cache manifest + etag
        else:
            keep cached manifest
    except network/parse/signature error:
        keep cached manifest; log at debug level; never block startup

    for each entry in payload.modules:
        if entry.channel not in accepted_channels: continue
        if entry.name in revoked (name-version): continue
        if entry.version <= installed_version(entry.name): continue
        if entry.api_version != CLIENT_API_VERSION: continue
        if entry.min_app_version > APP_VERSION: continue
        if not enough disk space: continue
        download entry.url -> temp/<name>-<version>.zip
        if sha256(temp) != entry.sha256: discard; continue
        if size(temp) != entry.size: discard; continue
        extract to modules/<name>/<version>.tmp/
        validate module.json (name, version, kind, entrypoint)
        verify the entrypoint exists
        atomically rename temp -> modules/<name>/<version>/
        record as pending
    apply pending on next restart or when the site is idle
```

Do not apply an update in the middle of a scrape. Do not delete the bundled
adapter or the previous working version.

## Storage layout

```
Documents\HouseFinder\
├─ modules\
│  └─ tecnorete\
│     ├─ 1.0.0\          # optional, downloaded
│     ├─ 1.1.0\          # downloaded
│     └─ current.json    # {"version": "1.1.0"} or similar pointer
└─ cache\
   ├─ modules.json
   └─ modules.etag
```

Bundled adapters remain inside the app (`housefinder/adapters/`) and are used
when no external module is active.

## Loading a module

Prefer loading by file path with a unique module name:

```python
import importlib.util
import json
from pathlib import Path

def load_adapter(module_dir: Path, class_name: str):
    spec = importlib.util.spec_from_file_location(
        f"housefinder_ext_{module_dir.parent.name}_{module_dir.name}",
        module_dir / "adapter.py",
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {module_dir}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, class_name)()
```

Practical rules:

- Insert the module directory into `sys.path` only if the module needs it.
- Ensure `housefinder` is importable (it is, inside the frozen app).
- Catch `Exception` during import; fall back to the bundled adapter.
- Optionally run the adapter in a subprocess for crash isolation.
- Never import a module before signature and hash verification.

## Registry

`get_all_adapters()` should merge:

1. bundled adapters (always available);
2. external modules (newer, compatible, verified), overriding by
   `source_name`.

Expose the active source in the GUI/log, e.g.
`tecnorete.it (module 1.1.0)` vs `tecnorete.it (bundled)`.

## UX

- Check on startup (after the main window is visible) and on the manual
  **Check for updates** action. The request uses `If-None-Match`, so an
  unchanged manifest costs one cheap conditional request.
- Ask the user before downloading, show determinate progress in the status
  bar, and confirm when the install finishes.
- Show a non-blocking status: "Module updates available (1)".
- Show changelog/notes before applying (or in the log after applying).
- Apply on next start/cycle, not mid-scrape.
- If an update fails to import or raises, disable it, revert to bundled and
  log the reason.
- Keep a `revoked` check even for cached manifests.

## Failure handling

| Situation | Behaviour |
|---|---|
| Offline / timeout | Use cached manifest or skip; app works normally. |
| Invalid signature | Discard manifest; keep current modules. |
| Hash/size mismatch | Discard the zip; keep current module. |
| Import error | Revert to bundled module; mark version bad locally. |
| New module returns 0 | Do not auto-revert; show a warning after repeated zeros. |
| Revoked version | Never load; fall back to bundled. |

## Privacy

The update check contacts GitHub and exposes the user's IP, as any web
request does. No user data, search terms or listings are sent. Mention this
in the app's README if desired.
