# Manifest format

`modules.json` is a JSON envelope. The `payload` is the manifest; the
`signature` is an Ed25519 signature over the payload's canonical JSON.

## Envelope

```json
{
  "schema": 1,
  "payload": {
    "schema": 1,
    "channel": "stable",
    "generated_at": "2026-12-05T12:00:00Z",
    "modules": [
      {
        "name": "tecnorete",
        "version": "1.1.0",
        "kind": "adapter",
        "api_version": 1,
        "min_app_version": "1.0.0",
        "class_name": "TecnoreteAdapter",
        "url": "https://github.com/<OWNER>/<REPO>/releases/download/v1.1.0/tecnorete-1.1.0.zip",
        "sha256": "64 lowercase hex characters",
        "size": 12345,
        "description": "Tecnorete adapter",
        "notes": "Fixes 0 listings after the markup change."
      }
    ],
    "revoked": []
  },
  "signature": "base64 Ed25519 signature"
}
```

The official schema is `schema/modules.schema.json`.

## Canonical JSON

Sign and verify exactly these bytes:

```python
json.dumps(
    payload,
    sort_keys=True,
    separators=(",", ":"),
    ensure_ascii=False,
).encode("utf-8")
```

Do **not** sign the pretty-printed file, and do not include the envelope's
`signature` field in the signed bytes. This makes formatting irrelevant.

## Fields

| Field | Meaning |
|---|---|
| `payload.schema` | Manifest format version. Currently `1`. |
| `payload.channel` | `stable` or `beta`. Apps may ignore other channels. |
| `payload.generated_at` | UTC ISO-8601 timestamp. Informational only. |
| `payload.modules` | One entry per module version. |
| `payload.revoked` | Versions the app must refuse, as `name-version` strings. |
| `modules[].name` | Module name; must match the folder and `module.json`. |
| `modules[].version` | Semver-like version of the module. |
| `modules[].kind` | `adapter` (Python code) or `rules` (JSON rules). |
| `modules[].api_version` | Adapter API version required by the module. |
| `modules[].min_app_version` | Oldest HouseFinder version that may load it. |
| `modules[].class_name` | Adapter class for `kind: "adapter"` (informational). |
| `modules[].url` | Direct download URL for the zip. |
| `modules[].sha256` | SHA-256 of the zip, lowercase hex. |
| `modules[].size` | Zip size in bytes. |
| `modules[].description` / `notes` | Optional UI/changelog text. |

## Compatibility rules for the app

For each entry, the app should accept the module only when all are true:

1. `payload.channel` is one the app understands (typically `stable`).
2. `entry.version` is newer than the installed/bundled version.
3. `entry.api_version` equals the adapter API the app implements.
4. `entry.min_app_version` is less than or equal to the running app version.
5. `name-version` is not in `payload.revoked`.
6. The signature, SHA-256 and size verify.

## Caching

- Send `If-None-Match` / `If-Modified-Since` if the host provides them.
- A `304 Not Modified` means "keep the cached manifest".
- Cache the last valid manifest and its signature in the app data folder.
- If the network fails, use the cached manifest or skip updating; never
  block startup or a scrape because the update check failed.

## Key rotation

The app embeds one public key. To rotate:

1. Generate a new pair.
2. Publish a new app version that accepts the new public key.
3. Sign new manifests with the new private key.
4. Revoke old modules if necessary.

For a transition period the app may embed two public keys and accept a
manifest signed by either. Keep the list short and documented.
