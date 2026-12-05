# tecnorete

Adapter for `tecnorete.it`.

## 1.1.0 - 2026-12-05

- Parse the current `<estate-card :estate="{...}">` Vue custom elements.
- Read the result count from
  `<template slot="estates-list-heading"><strong>N</strong> immobili</template>`
  (the old full-text search skipped `<template>` content).
- Keep the legacy `<div class="estate-card">` parser as a fallback.
- Verified live for Busto Arsizio: 18 listings (15 + 3 on `/pag-2`).

## 1.0.0

- Initial module packaged from the bundled HouseFinder adapter.
