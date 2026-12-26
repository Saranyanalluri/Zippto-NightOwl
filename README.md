# Zippto Night Owl

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Open%20in%20Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/)

**Where can Zippto make overnight delivery pay?** This project combines store-night economics, a free-delivery experiment and customer retention to identify where to run a controlled profitability pilot. The public dashboard lets reviewers inspect the evidence and stress-test the recommendation.

AccioJob India AI Open 2026 · Round 2 · Data Analyst (GenAI) Build · Completed and deployed

## Business problem and executive summary

Zippto needed to decide whether to expand overnight delivery, improve its economics or reduce service. Across **29,343 night orders**, the service lost **₹631,513.43 after fixed costs**. Free delivery raised orders per assigned user, but its financial effect remained inconclusive after adjustment. **Pilot in Bengaluru before expanding.**

[Dashboard](#dashboard) · [Review the deliverables](#competition-deliverables) · [Run locally](#quick-start)

## Key findings

Post-launch results cover **28 September–22 November 2026 IST**.

| Area | Verified finding | Implication |
| --- | --- | --- |
| Profitability | Night orders earned **₹48.71 per order** before fixed costs, against **₹70.23** in fixed cost per order. The after-fixed loss averaged **₹21.52 per night order**. | At unchanged unit economics, break-even requires **44.18%** more night orders. |
| Operational efficiency | **80.31%** of night orders arrived within the promised time, versus **66.58%** of day orders. | Track on-time delivery as a guardrail when testing rider-cost savings. The rates describe the two observed order populations. |
| Customer retention | **78.80%** of buyers with 28 days of follow-up repeated, or **5,907 of 7,496** eligible buyers. | Night buyers returned during the study. Behaviour after the promotion is unknown. |
| Free-delivery experiment | Night orders per assigned user rose **14.85%** (95% CI **10.09%–19.83%**). Estimated incremental contribution before shared fixed costs was **−₹157,497.20** (Holm-adjusted **p = 0.1102**). | The lift in demand is statistically significant. The estimated financial effect is inconclusive after adjustment. |

[Financial methodology](docs/FINANCIAL_METHODOLOGY.md) · [Experiment readout](reports/EXPERIMENT_READOUT.md) · [Independent validation](reports/FINAL_VALIDATION.md)

## City profitability and recommendations

The volume thresholds hold realized unit economics constant under the primary contribution convention.

| City | Observed night contribution | More volume to break even | Recommended action |
| --- | ---: | ---: | --- |
| Bengaluru | −₹17,815.72 | 3.58% | Run a four-week controlled profitability pilot. |
| Mumbai | −₹84,421.58 | 19.60% | Test basket-value and rider-cost improvements. |
| Gurugram | −₹265,379.95 | 106.24% | Confirm avoidable costs and likely demand recapture before reducing service. |
| Hyderabad | −₹263,896.17 | 105.02% | Apply the same cost and recapture checks before reducing service. |

For the pilot, compare after-fixed contribution per eligible store-night with a current-operations holdout. Require break-even and a positive contribution difference whose 95% confidence interval excludes zero. Guard against a decline of more than two percentage points in on-time delivery or mature seven-day repeat. [CFO memo](reports/CFO_MEMO.md)

The **Decision Simulator** illustrates the proposed levers. A historical replay combining **10% higher average order value**, **10% lower rider cost**, **20% lower fixed cost** and **₹10 more fee revenue per order** produces **+₹437,154.07** under the central pricing response. This is a hypothetical scenario for the pilot. [Scenario methodology](docs/SCENARIO_METHODOLOGY.md)

## Dashboard

[![Executive Overview showing night and day KPIs and contribution](reports/dashboard_screenshots/01_executive.png)](reports/dashboard_screenshots/01_executive.png)

<details>
<summary>Customer Retention screenshot</summary>

[![Customer Retention showing night-order frequency and cohort retention](reports/dashboard_screenshots/04_retention.png)](reports/dashboard_screenshots/04_retention.png)

</details>

The screenshots show the verified local build. The [live dashboard](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/) uses the public aggregate build.

| Page | What to review |
| --- | --- |
| Executive Overview | Night and day KPIs, contribution waterfall and city profitability ranking. |
| Operations | Order volume, GMV, on-time delivery and contribution. Download city-week aggregates. |
| Experiment | Free-delivery lift, confidence intervals and incremental economics on the original assignment population. |
| Customer Retention | Pooled weekly cohorts, complete-window repeat rates, grouped order frequency and assignment effects. |
| Decision Simulator | Compare the observed baseline with changes in volume, basket value, costs, fees, demand response and refund treatment. |
| Verified Answers and Data Quality | All 12 verified answers, summarized question headings, expandable SQL, the cleaning waterfall and an aggregate CSV download. |

**Public filtering limits.** Operations supports city, complete IST week and daypart filters. The hourly view covers the full network and launch window and excludes fixed overhead. Store and calendar-day detail, partial weeks, experiment-group filters in Operations, filtered buyer repeat and per-event time-to-repeat steps stay in the authorized local build. [Public dashboard scope](docs/PUBLIC_DASHBOARD.md) · [Authorized dashboard guide](docs/DASHBOARD_GUIDE.md)

## Analytical methods and architecture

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

- **Data quality.** Reconcile all **340,249** raw order rows, remove **3,702** surplus duplicates, exclude tests and preserve lineage. Standardize city names and convert timestamps to IST before applying the night window from **00:00 inclusive to 04:00 exclusive**. Keep cancellations and refunds separate and match refunds to their delivered parent orders. [Dataset inventory](docs/DATASET_INVENTORY.md) · [Processed data dictionary](docs/PROCESSED_DATA_DICTIONARY.md)
- **Unit economics.** Compute merchandise revenue as `22% × (gross GMV − discount)`, add recorded delivery fees and deduct rider and packaging costs. Net GMV subtracts parent-linked refunds once. Contribution sensitivities vary refund accounting. The ledger charges **₹2,300 per eligible store-night**, including nights with zero orders. Hour and experiment-group filters use variable contribution because fixed overhead cannot be allocated defensibly to those groups. [Financial methodology](docs/FINANCIAL_METHODOLOGY.md)
- **Retention.** Start weekly cohorts at the first observed night order. Require complete follow-up for fixed horizons and account for right-censoring in the time-to-second-order analysis. Keep assigned-user comparisons separate from descriptive results among buyers.

## Statistical rigor, validation and reproducibility

The intent-to-treat analysis includes all **42,000 assigned users**, including non-buyers. Its primary outcome is delivered night orders per assigned user. The analysis checks baseline balance, uses Welch unequal-variance inference, and cross-checks uncertainty with a user-level bootstrap. Shared night overhead stays outside arm comparisons. [Experiment methodology](docs/EXPERIMENT_METHODOLOGY.md)

| Check | Evidence |
| --- | --- |
| Original regression suite | **118 tests passed** using authorized inputs. |
| Targeted dashboard check | **13 tests passed**. Nine were local dashboard tests already in the original suite, and four exercised the public dashboard. |
| Independent verification | Raw-data reconstruction matched **12 answers**, **25 result rows** and **69 supporting checks**. It detected all **19 deliberate mutations**. |
| Reproducible build | Two isolated builds matched **81 artifacts** byte for byte. The run used Windows, Python 3.12 and SQLite 3.49.1. |
| Dataset-free CI | **68 synthetic tests** passed locally on the validated baseline. A hosted pass for `aad1127` was reported. [Workflow runs](https://github.com/Saranyanalluri/Zippto-NightOwl/actions/workflows/synthetic-tests.yml) |

After building the authorized local outputs, run the commands below to reproduce the chart exports and checks. Set `CHROME_PATH` to a local Chromium executable if needed for PNG export and the isolated release check.

```powershell
python scripts/generate_visualizations.py
python -m pytest -q -p no:cacheprovider
python -m scripts.verify_release
```

[Local validation report](reports/FINAL_VALIDATION.md) · [Workflow definition](.github/workflows/synthetic-tests.yml)

## Competition deliverables

| Reviewer task | Where to look |
| --- | --- |
| Understand the recommendation | [CFO memo](reports/CFO_MEMO.md) for the decision, evidence and pilot gates. |
| Explore the evidence | Open the [live dashboard](https://zippto-nightowl-wvte6ebe8u8qco4qlwohcd.streamlit.app/) and start with Executive Overview, then Experiment and Decision Simulator. |
| Check the business answers | Open Verified Answers and Data Quality for the results and compare with the [12 executable SQL queries](sql/). |
| Review the full submission | The **13-page final report** includes all **12 business answers**, the SQL appendix and the **one-page CFO memo**. The full audit, original answer pack and AI judgment record are supplied through the authorized competition channel. [Release inventory](RELEASE_NOTES.md) |

## Quick start

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)](#quick-start)

Use Python 3.12 from the repository root.

### Public aggregate dashboard

The checkout contains the [aggregate bundle](public_data/dashboard.json) needed to start [the public entry point](streamlit_public.py). [Public deployment guide](docs/PUBLIC_DASHBOARD.md)

```powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_public.py --server.address 127.0.0.1 --server.port 8501
```

### Authorized local dashboard

Obtain the organizer’s Zippto Night Owl v1.1 dataset. Place the nine original files in `zippto_night_owl_v1.1/` beside `app.py`, with `Core requirements.txt` and `The 12 business questions.txt` at the repository root. Use the [inventory](docs/DATASET_INVENTORY.md) to check filenames and hashes. Build the outputs if they are missing. With verified outputs and dependencies already in place, run only the final command for [`app.py`](app.py). Stop the public instance first if it occupies port 8501.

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

Open [the local dashboard](http://127.0.0.1:8501). Both versions work offline once their dependencies and inputs are in place.

## Data privacy, limitations and stack

- **Data access.** The repository contains code and reviewed aggregate evidence. Supplied data, organizer briefs, row-level derivatives, analytical databases and the private submission stay within authorized access. The supplied documentation contains no redistribution grant. Methodology links to local inputs and generated results resolve after setup.
- **Interpretation.** Refund adjustments remain an accounting sensitivity. Experiment inference lacks exposure logs and a documented planned allocation ratio. Within-study repeat is descriptive. City losses and hypothetical replays do not establish closure savings or future profitability. [Assumptions](docs/ASSUMPTIONS.md)
- **Technology.** Python 3.12, pandas, PyArrow, SQLite, NumPy, SciPy, Streamlit, Plotly and pytest. Browse [build and verification scripts](scripts/), [tests](tests/), [methodology](docs/), [aggregate evidence](reports/) and [CI workflows](.github/workflows/).
