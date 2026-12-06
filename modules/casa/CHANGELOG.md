# casa

Adapter for `casa.it`.

## 1.0.1 - 2026-12-06

- Detect both casa.it DataDome challenge layouts as CAPTCHAs:
  the visible "Ci assicuriamo di dialogare con te e non con un robot."
  copy, and the iframe-only `DataDome CAPTCHA` page
  (`geo.captcha-delivery.com`). The iframe page used to be treated as a
  blank page and reloaded instead of being kept open for manual solving.

## 1.0.0 - 2026-12-05

- Initial module packaged from the bundled HouseFinder adapter.
