# Development log

## Phase 0 · Workspace date 2026-12-21

- Recursively enumerated the workspace, including hidden entries, and inspected the two top-level briefs and all nine files under the dataset directory.
- Recorded SHA-256 baselines before profiling. Parsed every CSV record with Python’s standard library and loaded the JSON cost sheet. Checked row width, types, blanks, keys, categorical values, timestamps, assignment coverage and the observed structure of repeated IDs. The analysis used in-memory diagnostics and wrote no data outputs.
- Tested the refund join as documented and the candidate suffix-stripped relationship. Recorded the evidence, limitations and downstream consequences in the dictionary and assumptions.
- Confirmed the 16-week delivered-order window against the raw timestamp coverage and distinguished the follow-on refund events from launch operating nights.
- Compared all original file hashes after documentation against the baselines in the inventory. No upstream checksum manifest was supplied.

### Local environment

| Component | Version and status |
| --- | --- |
| Python | 3.12.10, Windows 11 AMD64, 64-bit |
| pip | 25.0.1, present |
| Python CSV, JSON, SHA-256 and date/time support | Standard library, used in P0 |
| tzdata | 2025.2, `ZoneInfo("Asia/Kolkata")` resolved and returned UTC+05:30 at launch |
| pandas and NumPy | 2.3.3 and 2.4.6, imports passed |
| SciPy | 1.15.3, import and a basic stats call passed |
| Streamlit and Plotly | 1.68.0 and 7.2.0, imports passed |
| DuckDB and statsmodels | Absent from the active interpreter |

The interpreter was the local Python 3.12 installation. The workspace had no Git repository. Phase 0 required no installation. DuckDB was preferred for later implementation. The installed SciPy and Streamlit/Plotly stack could support the later experiment analysis and local dashboard.

## Phase 1 · Raw data quality audit

- Reused the Phase 0 documentation and SHA-256 manifest. The audit validated all 11 originals before loading and after analysis.
- The configured package source returned no DuckDB distribution. Used the already installed pandas 2.3.3 and pytest 8.2.0, with both versions pinned in `requirements.txt`. No dependencies were added to the environment.
- Implemented the report generator and produced the JSON evidence, Markdown report and scalar CSV. The script uses raw records for timestamp counts and assigns record numbers for representative refund links.
- Verified 10,005 suffix-derived refund relationships independently using the Python standard library and quantified the raw join fan-out. Confirmed the 171 oversized discounts were limited to tests. Recorded the proposed cleaning policy and AI judgment evidence.
- Verified 42,000 unique assignments, fee consistency within the recorded qualifying night deliveries, and the 56-date operating calendar. The audit found zero empty store-nights in the source extract. A synthetic case confirmed that the calendar retains empty nights.
- Ran `python scripts/audit_data_quality.py` and `python -m pytest -q -p no:cacheprovider`. All 15 tests passed, including byte-for-byte reproduction of all three reports, source-hash verification, synthetic time boundaries and the independent refund check.
- P1 stopped at the raw audit. No cleaned output, business answers, experiment lift or public release was produced.

## Phase 2 · Deterministic cleaning

- Attempted an isolated, single official PyPI DuckDB install with a short timeout. Pip reported no matching distribution. Used the available pandas 2.3.3 and PyArrow 26.0.1 for cleaning and Parquet and the standard-library SQLite 3.49.1 engine for SQL. No new package was installed.
- Implemented the raw-to-canonical waterfall and one lineage record per original order row. The verified results are 1,133 exact duplicates, 2,569 equivalent duplicates, 900 distinct test exclusions, 316,981 delivered orders, 8,661 cancellations and 10,005 refunds.
- Joined distinct refund events to unique delivered parents and attached per-order rollups without changing gross GMV, discounts, fees or order grain. Retained both clocks and all 33 cross-launch events. The independent store calendar contains all 896 eligible rows and the assignment table retains all 42,000 records.
- Published Parquet and SQLite with the same canonical content and schema conventions. The initial workspace regeneration took 16.97 seconds. The regression test executes the pipeline twice on the same destination, checks byte-identical artifacts, compares SQLite and Parquet values and rechecks all 11 original hashes.
- The complete suite passed all 36 tests in 56.35 seconds with no warnings. The published SQLite file separately passed its integrity check and uniqueness verification.
- Documented the regeneration command and data dictionary. P2 stopped before contribution margin, answer queries, dashboards and P3.

## Phase 3 · Financial engine

- Read the official cost and question wording against the P2 handoff. Reused four canonical Parquet inputs and independently recomputed figures from the unchanged P2 SQLite database. No dependency changes or cleaning reruns were needed to build the engine.
- Used the stated cost formula as the primary interpretation. Added a 22% refund reversal, a full platform-funded refund and a 22% reversal bounded by the observation close. Preserved parent-placement attribution and measured event-timing differences separately.
- Implemented integer paise and exact ₹0.0001 revenue units. Produced a 316,981-row order dataset and an 896-row fixed-cost ledger. Each ledger row incurs ₹2,300, including the synthetic empty-night case, and the actual total is ₹2,060,800.
- Independently verified all four scenarios across 316,981 canonical orders, two launch bands and every store-night using SQLite refund aggregation and row-wise Decimal arithmetic. Confirmed all 11 original hashes and five P2 artifact hashes.
- The initial financial regeneration took 17.64 seconds. The rounding fixture caught an unsupported NumPy scalar conversion at the display boundary. Converting through the integer protocol corrected the issue without changing stored amounts. The rerun took 17.84 seconds and reproduced all six artifacts byte for byte.
- All 48 previous and new tests passed in 67.11 seconds with no warnings.
- Published the methodology, reconciliation, sensitivity and financial data. P3 stopped at validation metrics and did not produce the final answers, experiment analysis, dashboard or executive recommendation.

## Phase 4 · Official business answers

- Read both supplied copies of the questions and used the numbered dataset copy verbatim in the answer artifacts. Reused the P2 lineage and assignment data and the P3 order and calendar economics.
- Published a compact standalone SQLite database and 12 separately executable SQL files. The shared launch view matches the canonical IST flags. The contribution view appends independent store-night fixed-cost facts so empty store-nights retain their costs.
- Validated the query outputs against canonical records, distinct refund events, the prior audit and reconciliation reports, and exact Python ratios. The standalone database also passed its integrity check and the 12 queries reproduced from a fresh read-only connection.
- Wrote Markdown with full SQL, plus JSON and CSV with exact ratios and source metadata. The final run completed in 5.97 seconds. An isolated rerun reproduced the database and all four reports byte for byte. The original SHA-256 manifest and both source database hashes were unchanged.
- All 61 previous and new tests passed in 73.75 seconds. The P4 suite tested every query, including window boundaries, refund accounting, empty store-nights, experiment assignment denominators and exact ratio display.

## Phase 5 · Independent numerical verification

- Built an independent reference from the original CSVs and cost sheet. It uses aware datetimes, typed order identity, distinct parent-linked refunds, an independently enumerated store-night calendar, Decimal money and exact fractions. It opens the P1–P4 reports only after computing the reference results.
- Matched all 12 answers and their 25 exact rows in both JSON and CSV, and matched 69 supporting reconciliation checks. Reviewed all 12 SQL files and confirmed their bodies match the published P4 SQL text. No production discrepancy was found.
- Detected all 19 analytical mutations, including missing empty-night costs, duplicates, timestamp and launch boundary errors, refund double subtraction and fan-out, the active-user denominator and percentage-point confusion.
- The first synthetic run found a verifier-only conversion issue when a city had an integer zero refund balance. Converting the input to Decimal before scaling fixed that case. No production answers changed.
- Generated the verification report, exact comparison CSV, mutation CSV and JSON in 11.62 seconds. All 11 original SHA-256 hashes match the P0 inventory. P5 produced no experiment inference or recommendations.
- All 75 tests passed in 119.34 seconds. The integration checks reproduced all four P5 artifacts byte for byte and confirmed a nonzero CLI exit when a published count was deliberately changed.

## Phase 6 · A/B inference and incremental economics

- Reused the canonical assignment, customer and delivered-order financial datasets. Verified all 42,000 assignments, launch-day dates, exact Q12 counts, recorded night fees and original hashes. Found no documented allocation ratio and reported the sample ratio test under a stated hypothetical 50:50 split. No prior answer artifacts changed.
- Implemented user-level Welch inference, the log-ratio delta interval, 20,000 reproducible histogram bootstrap resamples and Holm adjustment for the secondary family. Verified the primary confidence intervals and p-value independently and cross-checked all 12 secondary Welch tests using SciPy's independent-sample API.
- Evaluated post-launch daytime and total orders and incremental economics scaled to 21,098 treatment assignments. Kept shared fixed costs outside both arms, evaluated all P3 refund scenarios and reported city, weekly, AOV and pre-period precision checks as supplementary or exploratory.
- The first synthetic bootstrap test interpolated percentiles over a short enumeration of the exact discrete distribution. Switched the reference calculation to exact empirical inverse-CDF quantiles. The production bootstrap and all published estimates were unchanged by that correction.
- The final runner completed in 5.32 seconds. All 84 tests passed in 126.67 seconds, including byte-for-byte reproducibility of all five P6 reports. All 11 original sources and the four canonical and verification inputs retained their hashes. P6 stopped before P7.

## Phase 7 · Customer behaviour and retention

- Reused P2 assignments and P3 delivered-order economics, and verified Q8 at 7,687 out of 8,968. Reconciled nightly GMV, refunds and contribution before fixed costs to P3, and preserved P6 assigned-user and night-order counts and repeat probabilities.
- Built first-observed calendar cohorts, mature 7-, 14- and 28-day repeat rates, weekly new and returning buyer counts, and Kaplan–Meier follow-up. Synthetic tests verified same-timestamp repeats, events at the inclusive horizon, the exclusive observation end and tied event/censor times.
- Kept all 42,000 users in a separate four-endpoint ITT family. Buyer-only proportions and mature arm cohorts are descriptive. No subgroup was selected by observed treatment response for inference.
- Profiled promo codes, merchandise discounts and zero fees separately, crossing those markers with order frequency, buyer stage, calendar week and assignment. Compared pre-launch frequency strata and explicitly recorded the limits of observing habit formation during an active offer.
- Generated the six P7 reports and local analytical tables in 5.54 seconds. The targeted integration test reproduced all six files byte for byte. Original hashes, the canonical databases and the previously verified answer artifacts remained unchanged.
- All 93 prior and new tests passed in 129.45 seconds with no warnings. P7 stopped before P8.

## Phase 8 · Night profitability, break-even and scenarios

- Read P3–P7 outputs and reused the validated night ledger, hourly canonical contribution, P6 experimental pricing contrast and P7 pre-launch frequency segments. P8 reconciles to P3 and P4 Q6, Q7 and Q9 and preserves all verified answers.
- Produced reconciled contribution bridges, city and store ranks, weekly overviews and hourly variable economics. Every eligible store-night is charged once, with no hour or customer overhead allocation. All 16 stores and 896 nights are retained.
- Calculated break-even across four refund variants on the network, cities and stores. Verified the integer order target and the order immediately below it against exact rational unit contribution. Modeled positive fee changes with low, anchor and high traffic loss.
- Froze store, city and weekday candidate policies on weeks 1–4, then compared conditional outcomes in weeks 5–8. Separately varied avoidable fixed costs, recapture, demand and variable costs. The stronger-city and stronger-store policies selected the same footprint in this dataset.
- Published the decision matrix, scenario method, ranked monitored actions and local analytical tables. The runner generated 1,676 scenario rows in 1.97 seconds. Original source hashes and all protected prior artifacts remained unchanged.
- All 102 previous and new tests passed in 130.47 seconds. The integration test reproduced all 11 P8 report artifacts byte for byte. P8 stopped before P9.

## Phase 9 · Executive visualizations and design system

- Reused P3–P8 reported results and protected the original sources, analytical outputs and previously verified answers with before-and-after hashes. Added 24 Plotly figures in five business categories and kept presentation code separate from financial calculations.
- Built a self-contained offline HTML gallery, individual local HTML assets and six priority PNGs at 2× resolution. Local Chromium supplied static rendering without adding Kaleido. Plotly was already installed and is pinned for regeneration.
- Inspected desktop renders of all 24 charts and then rechecked the six final priority exports and the gallery. The initial render exposed clipped methodology captions and a partly obscured primary-effect point label. Moved captions into a fixed bottom margin and repositioned the label. A final Chromium DOM probe confirmed 24 rendered charts and all captions inside their frames below the axis titles.
- The final generation took 3.03 seconds. All 109 prior and new tests passed in 92.03 seconds. Checks include source values, interval bounds, city and store coverage, cohort missingness and gallery generation with network access blocked. P9 stopped before P10.

## Phase 10 · Local Streamlit dashboard

- Added the six-page app, reused P9 figures and the P8 scenario engine, and pinned the installed Streamlit 1.68.0. The app reads local SQLite and report files with cached operating inputs and filter results.
- Joined exploratory orders to an independently filtered operating calendar. Confirmed that zero-order eligible nights keep their charges, and that hourly and assignment-group views report contribution before fixed costs. Experiment, retention and verified answers retain their published populations.
- Added nine dashboard tests, including startup, city-to-store drill-down, date filters, empty selections, scenario baseline and control effects, and download preservation. All 118 tests passed in 97.76 seconds in the final run. Before and after checks covered 23 protected analytical files and all 11 original source hashes.
- Chromium exposed stale widget values returning after reset and another filter change. Set reset values explicitly, then replayed navigation, drill-down, filters, all eight simulator controls and three downloads. The offline browser replay saved six screenshots and finished in 11.96 seconds.

## Phase 11 · Submission documents

- Wrote the CFO memo from the verified P6–P8 findings. The contribution, experiment, retention, city break-even and scenario values reconcile to those reports. The pilot thresholds are proposed decisions. Chrome exported the memo and Windows PDF rendering confirmed one A4 page with readable text, currency glyphs and table cells.
- Created the README and the M1–M7 submission index, and consolidated the AI judgment record around evidence, corrections and review responsibilities. Checked 87 documentation links, 12 README commands and all pinned Python packages. P11 changed no analytical or dashboard implementation.
- Reused the P4 answer artifacts byte for byte. Confirmed all 12 exact questions, units, assumptions and executable SQL, and replayed all queries against read-only SQLite. A fresh P5 run into a temporary output directory verified 12 of 12 questions and detected 19 of 19 mutations in 33.19 seconds. All 11 original source hashes and 23 protected analytical hashes were unchanged.

## Phase 12 · Final local release validation

- Ran the full regression suite once. All 118 tests passed in 317.56 seconds with other checks running. Two clean builds in temporary roots matched 81 artifacts byte for byte, verified all 12 answers and detected all 19 mutations. All 11 source and 23 protected hashes were unchanged. The replay took 432.30 seconds.
- Restarted the loopback dashboard with the README command and ran the desktop Chromium smoke. Added explicit empty-state and store-night cost assertions to the browser test. Six pages, all eight controls and three downloads passed with zero external HTTP requests. Published screenshots were preserved.
- Checked M1–M7 against the supplied brief, confirmed the CFO PDF is one A4 page and reviewed the submission claims and asset inventory. Removed the historical user-specific interpreter path and ten generated bytecode files. The seven package pins and their dependency closure passed. The unrelated global package conflict is recorded in the validation report.
- Recorded that the supplied material contains no redistribution grant. Kept the dataset, derived records and dashboard local. No analytical or dashboard functionality changed.

## Phase 13 · Private submission package

- Assembled `submission/` with all seven mandatory deliverables, frozen code and SQL, dependency pins, six selected dashboard screenshots, the submission guide, a five-minute walkthrough and judge Q&A. The 99-file directory totals 1,949,565 bytes. Verified the 98 manifest entries and 172 local links, including targets deferred until local data setup.
- Checked the packaged copy using a separate temporary local overlay populated with authorized inputs and existing frozen outputs. All 12 queries executed and returned 25 result rows. The documented startup command and all six Chromium pages passed, with zero external requests. Removed the temporary overlay after its SQLite handle was released. All 11 source and 23 protected hashes still match P12.
- Retained the organized directory because archive acceptance is unspecified. The package excludes the supplied dataset, row-level derivatives and bulky generated outputs. No future GitHub package was created. Analytical code and dashboard functionality were unchanged.

## Phase 14 · Local Git preparation

- Found no existing Git history or remote. After the workspace blocked updates to `.git/config`, initialized separate local Git metadata in `.p14-git/` and set the requested `origin`. The target GitHub repository could not be reached for remote history inspection. No push, tag publication, release or visibility change was performed.
- Staged an explicit public set of code, SQL, tests, methodology, aggregate evidence and two reviewed screenshots. Excluded the organizer briefs and dataset, private package, SQLite and Parquet outputs, and detailed exports. Synthetic test identifiers now fall outside the source ID range while retaining the same test cases. No analytical implementation or dashboard functionality changed.
- Validated the GitHub workflow syntax and ran its exact test command from a dataset-free export of the index. It passed 68 tests with seven integration cases deselected. The existing P12 evidence records 118 full local tests, 12 independently verified answers and 19 detected mutations. Hosted CI has yet to run.
- Prepared the v1.0.0 draft, repository description and topics. No license was added. The README explains how reviewers can obtain authorized data and regenerate the dashboard and results locally.
