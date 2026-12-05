# Release checklist

## Before tagging

- [ ] Module `version` bumped in `modules/<name>/module.json`.
- [ ] Module `CHANGELOG.md` updated.
- [ ] Adapter tests pass in the HouseFinder app repo.
- [ ] Live check done if possible (note city/date in the changelog).
- [ ] `api_version` unchanged, unless the app's adapter API changed.
- [ ] `min_app_version` correct for users on older installers.
- [ ] `python -m pytest` passes locally.
- [ ] `python scripts/build_release.py ...` and
      `python scripts/verify_release.py ...` pass locally.

## Publish

```powershell
git add .
git commit -m "tecnorete 1.1.0: parse estate-card JSON"
git push origin main

git tag v1.1.0
git push origin v1.1.0
```

The **Release modules** workflow runs automatically.

## After publishing

- [ ] Workflow is green.
- [ ] Release contains `modules.json`, `SHA256SUMS` and the expected zips.
- [ ] `modules.json` downloads from
      `https://github.com/<OWNER>/<REPO>/releases/latest/download/modules.json`.
- [ ] Signature verifies with the committed public key.
- [ ] `url` values point at the new tag.
- [ ] App check sees the new version and installs it on a test machine.

## Rolling back

1. Fix the module and publish a new patch version (preferred).
2. Or add the bad `name-version` to `revoked.json`, rebuild and publish.
3. Do not delete a bad release asset if users may have cached it; revocation
   is what the app checks.

## Key rotation

1. Generate a new pair with `scripts/generate_keys.py --force`.
2. Update `keys/housefinder-modules.pub` in this repo.
3. Update the `MODULE_SIGNING_KEY` secret.
4. Ship a HouseFinder app update that embeds the new public key.
5. Publish a new manifest signed with the new key.
6. Optionally keep the old key accepted for one transition release.

## Versioning examples

| Change | Version | `api_version` |
|---|---|---|
| Selector/regex fix | patch (`1.1.1`) | same |
| New site coverage | minor (`1.2.0`) | same |
| Output/behaviour change | major (`2.0.0`) | same |
| App adapter API change | major | bump |

## Common mistakes

- Tagging without bumping `module.json` (CI publishes the old version).
- Committing the private key (check `git status` before pushing).
- Pointing `url` at `latest` instead of the concrete tag (breaks caching).
- Forgetting to update the public key in the app after rotation.
- Applying updates mid-scrape (wait for the next cycle/restart).
