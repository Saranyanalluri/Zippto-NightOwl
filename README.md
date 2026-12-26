# Zippto Night Owl

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)](#quick-start)
[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Open%20in%20Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/)

An overnight-delivery profitability study that combines order-level unit economics, a free-delivery experiment, customer retention and a local decision simulator.

**India AI Open 2026 · Round 2 · Data Analyst (GenAI) Build**

**Status · Completed and deployed.** The [live dashboard](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/) uses the public aggregate build. The full analysis and submission documents are retained for authorized review.

## Contents

- [Business problem and executive summary](#business-problem-and-executive-summary)
- [Dashboard](#dashboard)
- [Architecture and workflow](#architecture-and-workflow)
- [Analytical methods](#analytical-methods)
- [City profitability and decision simulator](#city-profitability-and-decision-simulator)
- [Stack and repository structure](#stack-and-repository-structure)
- [Quick start](#quick-start)
- [Reproduction and testing](#reproduction-and-testing)
- [Competition deliverables](#competition-deliverables)
- [Limitations and data availability](#limitations-and-data-availability)

## Business problem and executive summary

Zippto needed to decide whether to expand overnight delivery, change its economics or reduce service. The analysis measures how much demand free delivery generated, whether orders covered the cost of operating overnight and where a controlled pilot was most defensible. The post-launch window runs from 28 September through 22 November 2026 IST.

| Evidence | Finding | Decision implication |
| --- | --- | --- |
| Observed profitability | **−₹631,513.43** after fixed costs across **29,343** night orders. Contribution was **₹48.71 per order** before fixed costs, against **₹70.23 per order** in fixed cost. | At unchanged unit economics, break-even requires **44.18%** more night orders. |
| Experiment estimate | Free delivery increased night orders per assigned user by **14.85%** (95% CI **10.09%–19.83%**). Estimated incremental contribution before shared fixed costs was **−₹157,497.20**, inconclusive after Holm adjustment (**p = 0.1102**). | Higher order volume does not establish a financial benefit. |
| Observed retention | **78.80%** of night buyers with a full 28-day follow-up placed another night order. | Repeat demand supports testing a better offer. Persistence after the promotion is unknown. |

**Recommendation.** Run a controlled profitability pilot in Bengaluru, improve basket value and rider economics in Mumbai, and verify avoidable costs and demand recapture before reducing service in Gurugram or Hyderabad. [CFO memo](reports/CFO_MEMO.md)

## Dashboard

The [live dashboard](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/) has six pages.

| Page | What you can review |
| --- | --- |
| Executive Overview | Night and day KPIs, the contribution waterfall and the city profitability ranking. |
| Operations | Delivery volume, GMV, on-time delivery and contribution by city, complete IST week and daypart. Download city-week aggregates. |
| Experiment | Free-delivery lift, confidence intervals and incremental economics on the original assignment population. |
| Customer Retention | Pooled weekly cohorts, complete-window repeat rates, grouped order frequency and assignment effects. |
| Decision Simulator | Compare the observed baseline with hypothetical changes to volume, basket value, costs, fees, demand response and refund treatment. |
| Verified Answers and Data Quality | All 12 verified answers with summarized headings, expandable SQL, the cleaning waterfall and independent verification counts. Download the aggregate answers as CSV. |

**Public filtering limits.** Operations allows either city, complete-week and daypart filters, or a network-hour view over the full launch window. Hourly contribution excludes fixed overhead. Store and calendar-day detail, partial weeks, experiment-group filtering in Operations, filtered buyer repeat and per-event time-to-repeat steps remain in the authorized local version. [Public dashboard scope](docs/PUBLIC_DASHBOARD.md)

[![Executive Overview showing night and day KPIs and contribution](reports/dashboard_screenshots/01_executive.png)](reports/dashboard_screenshots/01_executive.png)

[![Customer Retention showing night-order frequency and cohort retention](reports/dashboard_screenshots/04_retention.png)](reports/dashboard_screenshots/04_retention.png)

The screenshots come from the verified local build. [Authorized dashboard guide](docs/DASHBOARD_GUIDE.md)

## Architecture and workflow

```mermaid
flowchart TD
    Inputs["Authorized local inputs"] --> Audit["Audit and checksum validation"]
    Audit --> Clean["Canonical orders, refunds and lineage"]
    Clean --> Finance["SQLite and Parquet financial tables"]
    Finance --> SQL["Official SQL answers"]
    Finance --> Models["Experiment, retention and scenarios"]
    Inputs --> Reference["Independent raw-data reconstruction"]
    Reference --> Comparison["Compare reconstructed and SQL results"]
    SQL --> Comparison
    SQL --> Output["Local reports and Streamlit dashboard"]
    Models --> Output
    Comparison --> Output
```

The pipeline verifies original SHA-256 hashes, audits and cleans the inputs, and builds the financial tables and eligible store-night ledger. It then executes the official SQL and checks it independently from the raw files. Experiment, retention and scenario models reuse the validated data. Streamlit reads the generated outputs locally. [Dataset inventory](docs/DATASET_INVENTORY.md) · [Processed data dictionary](docs/PROCESSED_DATA_DICTIONARY.md)

## Analytical methods

### Data quality and cleaning

Reconciliation accounts for all **340,249** raw order rows. Cleaning removes **3,702** surplus duplicates after comparing normalized records, excludes test orders and retains cancellations and refunds separately. Order times are converted to IST before applying the **00:00 inclusive to 04:00 exclusive** night window. Refund IDs are reconciled to their delivered parent orders, and source-row lineage is preserved. [Final validation](reports/FINAL_VALIDATION.md)

### Unit economics

Under the primary convention, merchandise revenue is `22% × (gross GMV − discount)`. Recorded delivery fees are added and rider and packaging costs deducted to obtain variable contribution. Net GMV subtracts parent-linked refunds once. The contribution model tests alternative refund adjustments separately.

Night overhead is **₹2,300 per eligible store-night**. The ledger retains scheduled nights with zero orders and charges each eligible night once. Hour and experiment-group filters show variable contribution because those filters cannot defensibly allocate the fixed ledger. [Financial methodology](docs/FINANCIAL_METHODOLOGY.md)

### A/B experiment

The intent-to-treat analysis includes all **42,000** assigned users, including users who placed no orders. Night orders per assigned user are the primary outcome. The analysis checks baseline balance, estimates the treatment effect with unequal-variance inference, and cross-checks uncertainty with a user-level bootstrap. Shared night overhead stays outside the arm comparison. Exposure logs and the planned allocation ratio were unavailable. [Experiment methodology](docs/EXPERIMENT_METHODOLOGY.md) · [Experiment readout](reports/EXPERIMENT_READOUT.md)

### Customer retention

Weekly cohorts start with the first observed night order. Fixed-horizon repeat includes only buyers with enough follow-up. The time-to-second-order analysis accounts for right-censoring, and assigned-user comparisons are kept separate from descriptive results among buyers. The **78.80%** 28-day result counts **5,907 of 7,496** eligible buyers. [Final validation](reports/FINAL_VALIDATION.md)

## City profitability and decision simulator

The observed losses and break-even thresholds below use the primary contribution convention. Required volume assumes unchanged order economics.

| City | Observed night contribution | Volume increase to break even | Next step |
| --- | ---: | ---: | --- |
| Bengaluru | −₹17,815.72 | 3.58% | Run a controlled pilot |
| Mumbai | −₹84,421.58 | 19.60% | Test basket and rider-cost improvements |
| Gurugram | −₹265,379.95 | 106.24% | Review avoidable costs and demand recapture |
| Hyderabad | −₹263,896.17 | 105.02% | Apply the same cost and recapture checks |

In **Decision Simulator**, vary volume, basket value, rider and fixed costs, delivery fees, pricing response, demand and refund assumptions. One **hypothetical** historical replay combines 10% higher average order value, 10% lower rider cost, 20% lower fixed cost and ₹10 more fee revenue per order. Under the central pricing response, modeled contribution reaches **+₹437,154.07**. Treat that as a pilot hypothesis. [CFO memo](reports/CFO_MEMO.md) · [Scenario methodology](docs/SCENARIO_METHODOLOGY.md)

## Stack and repository structure

**Python 3.12 · pandas · PyArrow · SQLite · NumPy · SciPy · Streamlit · Plotly · pytest**

| Path | Contents |
| --- | --- |
| [`app.py`](app.py) | Full dashboard for authorized local data |
| [`streamlit_public.py`](streamlit_public.py) | Public aggregate dashboard and deployment entry point |
| [`public_data/dashboard.json`](public_data/dashboard.json) | Reviewed aggregate inputs for the public entry point |
| [`scripts/`](scripts/) | Auditing, data preparation, analytics, dashboard helpers and independent verification |
| [`sql/`](sql/) | Executable queries for the 12 official answers |
| [`tests/`](tests/) | Synthetic fixtures and dataset-backed integration tests |
| [`docs/`](docs/) | Methodology, data inventory and dashboard guide |
| [`reports/`](reports/) | Reviewed aggregate evidence and dashboard screenshots |
| [`.github/workflows/`](.github/workflows/) | Dataset-free GitHub Actions workflow |

## Quick start

### Public aggregate dashboard

From the repository root with Python 3.12, install the pinned dependencies and run the public entry point. The bundled aggregates are sufficient for startup. [Public dashboard scope and deployment](docs/PUBLIC_DASHBOARD.md)

```powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_public.py --server.address 127.0.0.1 --server.port 8501
```

### Authorized local dashboard and analysis

1. Obtain the authorized **Zippto Night Owl v1.1** dataset from the India AI Open organizer or your competition workspace.
2. Put the nine original dataset files in `zippto_night_owl_v1.1/` beside `app.py`. Put `Core requirements.txt` and `The 12 business questions.txt` in the repository root. The [inventory](docs/DATASET_INVENTORY.md) lists the filenames and expected hashes.
3. Install the pinned dependencies and run the build commands below if the verified outputs are missing. With outputs already present, run only the final `streamlit run app.py` command. Stop the public instance first if it is using port 8501.

```powershell
python -m pip install -r requirements.txt
python scripts/audit_data_quality.py
python scripts/clean_data.py
python scripts/run_financials.py
python scripts/run_questions.py
python scripts/verify_answers.py
python scripts/run_experiment.py
python scripts/run_retention.py
python scripts/run_profitability.py
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

Open [the local dashboard](http://127.0.0.1:8501). The app works offline after setup. Generated databases and detailed results stay in the local workspace.

## Reproduction and testing

After building the data, run the following from the repository root. Local Chromium is required for PNG export and the isolated release replay. Set `CHROME_PATH` if Chromium is outside its standard location. The exact-byte reference used Windows, Python 3.12 and SQLite 3.49.1.

```powershell
python scripts/generate_visualizations.py
python -m pytest -q -p no:cacheprovider
python -m scripts.verify_release
```

| Check | Evidence |
| --- | --- |
| Original full regression | **118 tests passed** using authorized inputs. |
| Targeted dashboard check | **13 tests passed**, comprising nine local dashboard tests from the original suite and four public dashboard tests. These checks overlap the original count. |
| Independent raw-data verification | **12 answers**, **25 result rows** and **69 supporting checks** matched. All **19 deliberate mutations** were detected. |
| Reproducible build | Two isolated builds matched **81 artifacts** byte for byte. |
| Dataset-free CI | The workflow command passed **68 synthetic tests** locally on the validated baseline. A hosted pass for `aad1127` was reported. [GitHub Actions workflow runs](https://github.com/Saranyanalluri/Zippto-NightOwl/actions/workflows/synthetic-tests.yml) |

[Local validation report](reports/FINAL_VALIDATION.md) · [Workflow definition](.github/workflows/synthetic-tests.yml)

## Competition deliverables

The competition submission includes a **13-page final report**, all **12 verified business answers** with an executable SQL appendix, and a **one-page CFO memo**. The report and original answer pack are supplied through the authorized competition channel. The repository includes reviewed aggregate evidence and reproduction code.

- **Data quality and unit economics** · regenerate the full audit locally and review the [financial methodology](docs/FINANCIAL_METHODOLOGY.md).
- **SQL answers and experiment** · [12 query files](sql/) and the [experiment readout](reports/EXPERIMENT_READOUT.md). The build regenerates the official answer table.
- **Dashboard and decision memo** · [dashboard guide](docs/DASHBOARD_GUIDE.md) and [editable CFO memo](reports/CFO_MEMO.md). The one-page PDF stays in the private submission.
- **AI judgment** · the private review record describes AI-assisted work, verification and genuine corrections. [Release inventory](RELEASE_NOTES.md)

## Limitations and data availability

- Refund adjustments to contribution remain an accounting sensitivity. Experiment inference lacks exposure logs and a documented planned assignment ratio.
- Within-study repeat is descriptive. The dataset has no post-promotion follow-up for estimating durable habits.
- Scenario results depend on assumptions about demand, recapture and realizable cost savings. City losses alone do not establish savings from closure.
- Supplied data, organizer briefs, row-level derivatives, analytical databases and the private package stay local. The supplied documentation contains no data redistribution grant. Links in methodology files to these inputs and generated reports resolve after local setup. [Assumptions](docs/ASSUMPTIONS.md)

Competition problem and dataset attributed to **India AI Open 2026**, Round 2, Data Analyst (GenAI) Build, **Zippto Night Owl**.
