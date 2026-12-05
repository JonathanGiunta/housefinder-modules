# Changelog

All notable changes to the HouseFinder module repository are documented here.
Module-specific notes live in each module's `CHANGELOG.md`.

## [1.1.0] - 2026-12-05

### Added
- Initial signed module repository.
- `tecnorete` 1.1.0: parse the new `<estate-card :estate="{...}">` JSON
  layout and the `estates-list-heading` total count. Fixes the 0-listings
  regression.

### Infrastructure
- Ed25519 manifest signing.
- GitHub Actions release workflow (build, sign, verify, publish).
- Schema for the manifest and module descriptors.
- Local build/verify scripts and release tests.
