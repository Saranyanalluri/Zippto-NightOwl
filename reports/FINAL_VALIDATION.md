# Final release validation

The full regression suite ran once and passed **118 tests** in 317.56 seconds while other release checks ran.

## Reproducibility

`python -m scripts.verify_release` ran the P1–P9 analytical commands twice in separate temporary roots without preexisting processed data or reports. Both runs matched each other and the publication byte for byte on 81 files, including SQLite, Parquet, numerical reports, answer exports and chart HTML. Each build also regenerated six static PNGs, which were checked by inventory because raster encoding can vary by browser. The replay took 432.30 seconds while some checks ran concurrently.

Each isolated build executed the 12 published queries and independently reconstructed the results from the raw inputs. It matched all 25 answer rows, all 69 supporting checks and detected all 19 mutations. The original files and protected outputs passed SHA-256 checks before and after the replay.

## Integrity and submission audit

All 11 original source files matched the P0 SHA-256 inventory. All 23 protected analytical files matched the P11 baseline, including the three analytical SQLite databases, 12 SQL files and three official answer exports. The CFO PDF has exactly one A4 page (594.96 × 841.92 pt). The P11 rendered proof was visually checked for readable text and table content. The six dashboard screenshots, 24 interactive chart files and six chart PNGs are present.

| Requirement | Evidence checked |
| --- | --- |
| M1 · Data quality | Counts and fixes for duplicates, city spelling, mixed UTC/IST, refunds and test orders reconcile to the cleaning waterfall. |
| M2 · Unit economics | Night margin is −₹21.52 per order under the primary treatment. Cost and city totals reconcile to the operating ledger. Hour-specific results use variable contribution. |
| M3 · Official questions | The 12 exact questions have executable SQLite SQL, values, units, assumptions and independent comparisons. |
| M4 · Experiment | Assignment integrity, conversion, frequency, AOV, margin, confidence intervals and early-versus-late effects are covered. The planned ratio and exposure are unavailable. The 14.85% volume lift is statistically significant. The −₹157,497 contribution estimate is inconclusive after Holm adjustment (p = 0.1102). |
| M5 · Dashboard | All six metrics, required filters and store-date drill-down are present. Unsupported overhead allocations are withheld. |
| M6 · Memo | One A4 page with a decision, three pieces of evidence, city guidance, pilot gates and risks. The ₹631,513.43 loss, 44.18% break-even growth, 78.80% eligible 28-day repeat and hypothetical ₹437,154 result agree with the verified reports. |
| M7 · AI judgment | The record names AI-assisted work, provides reproducible checks, explains genuine corrections and records human review responsibilities. |

See the [release notes](../RELEASE_NOTES.md) for the public inventory. The private competition package contains the submission index and full evidence.

## Desktop browser

The README command started Streamlit on `127.0.0.1:8501`. Chromium at 1440 × 1000 opened all six pages, drilled from Bengaluru to SBEN01, exercised week, daypart, hour and experiment-group filters, verified reset and an empty store selection, and exercised all eight simulator controls. The date-range intersection and zero-order eligible nights are covered by regression tests. All three CSV downloads passed. The official CSV matched byte for byte.

The SBEN01 filtered CSV kept 56 eligible store-nights and ₹128,800 in fixed costs. Day selections carried zero night overhead. Hour and group selections showed contribution before fixed costs. Browser instrumentation observed zero external HTTP requests with external host resolution blocked. The replay took 41.61 seconds while other release checks ran. It wrote six temporary screenshots without replacing the published set.

## Release hygiene

- The credential scan found no matching secret patterns or credential filenames. Source CSV headers and common email and Indian mobile patterns showed no direct contact fields or matches. Customer and rider IDs remain linkable across files.
- The organizer brief and dataset README carry no redistribution license or grant. Supplied data and row-level derivatives remain local unless authorized. Publication was outside this phase.
- The largest files are the three analytical SQLite databases (87.38, 80.07 and 44.62 MiB) and original orders CSV (35.21 MiB). Files of at least 1 MiB contained no exact duplicates. SQLite and Parquet serve different existing interfaces. The embedded and shared Plotly bundles support standalone and individual offline views.
- All seven declared pins match the installed versions, and all constraints in the 42-distribution project dependency closure passed. Global `pip check` flagged an unrelated pre-existing `azure-iot-device` / `paho-mqtt` conflict outside that closure. Neither package is required by this project. The browser check uses Chromium and Node.js with a built-in WebSocket API.
- Removed the old user-specific interpreter path from the development log. Chromium fallback paths are standard installation locations with a documented `CHROME_PATH` override. No machine-specific absolute path is required for the analytical replay or dashboard.
- Removed ten generated Python bytecode files from three checked workspace cache directories. No source or protected file was removed.

## Disposition

Local release accepted. The browser script gained explicit tests for empty results and the store-night charge in the filtered CSV. Documentation records the missing redistribution grant. The analytical implementation and dashboard functionality were unchanged. No release-blocking defect remains.
