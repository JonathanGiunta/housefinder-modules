# Changelog

All notable changes to the HouseFinder module repository are documented here.
Module-specific notes live in each module's `CHANGELOG.md`.

## [1.2.1] - 2026-12-06

### Fixed
- `casa` 1.0.1: detect both casa.it DataDome challenge layouts as
  CAPTCHAs. The sentence "Ci assicuriamo di dialogare con te e non con un
  robot." and the iframe-only `DataDome CAPTCHA` page
  (`geo.captcha-delivery.com`) are now kept open for manual solving instead
  of being reported as a blank page and reloaded. Query strings such as
  `priceMax=600000` inside the challenge URL no longer look like listing
  content.

## [1.2.0] - 2026-12-05

### Added
- Module packages for every implemented HouseFinder adapter:
  `asteannunci`, `astegiudiziarie`, `casa`, `engelvoelkers`, `gabetti`,
  `idealista`, `immobiliare`, `portalevendite`, `subito`, `tempocasa` and
  `topcasa` (all 1.0.0).
- `immobiliare` and `tempocasa` ship their completed parsers; they stay
  disabled in the app while the sites block automated access.
- Test that every module folder is packaged into the signed manifest.

### Notes
- `tecnorete` remains at 1.1.0 with the estate-card JSON fix.
- The `remax` and `trovacasa` placeholders are not packaged because they have
  no parser yet.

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
