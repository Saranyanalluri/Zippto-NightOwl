# Zippto Night Owl

India AI Open 2026 · Round 2 · Data Analyst (GenAI) Build

An overnight-delivery profitability study with a free-delivery experiment, customer retention analysis and a local decision dashboard.

## Executive summary

- Night deliveries lost **₹631,513.43** after fixed costs. Variable contribution averaged **₹48.71 per order** against ₹70.23 in fixed cost per order. Break-even at unchanged economics requires **44.18% more orders**.
- Free delivery lifted night orders per assigned user by **14.85%** (95% CI 10.09%–19.83%). Estimated incremental contribution before fixed costs was **−₹157,497**, with Holm-adjusted p = 0.1102.
- **78.80%** of buyers with complete 28-day follow-up repeated. The recommendation is a controlled profitability pilot in Bengaluru, operational optimization in Mumbai, and an avoidable-cost review in Gurugram and Hyderabad. [CFO memo](reports/CFO_MEMO.md)

![Executive dashboard with night and day performance](reports/dashboard_screenshots/01_executive.png)

![Customer retention dashboard with aggregate repeat results](reports/dashboard_screenshots/04_retention.png)

## Data, methods and stack

The organizer's Zippto Night Owl v1.1 dataset contains 340,249 raw order rows and 42,000 experiment assignments. Cleaning preserves row lineage, normalizes timestamps to IST, standardizes city keys, removes surplus duplicates and test orders, and links refunds to parent orders. The model charges fixed costs once per eligible store-night. Experiment estimates use assignment, and retention cohorts account for incomplete follow-up. [Financial methodology](docs/FINANCIAL_METHODOLOGY.md) · [Experiment readout](reports/EXPERIMENT_READOUT.md)

Python, pandas and PyArrow support data preparation and Parquet. SQLite runs the official SQL queries. NumPy and SciPy support inference, Plotly and Streamlit power the dashboard, and pytest runs the regression checks.

## Set up and run locally

Use an authorized competition copy of Zippto Night Owl v1.1 or request access from the India AI Open organizer. Place the nine original files in `zippto_night_owl_v1.1/` beside `app.py`. Place `Core requirements.txt` and `The 12 business questions.txt` in the repository root. The [inventory](docs/DATASET_INVENTORY.md) lists names and the required byte hashes. The repository excludes these inputs, generated databases, record-level outputs and the private submission.

From the repository root with Python 3.12, install the dependencies and run the local build in order. The dashboard is ready after the profitability step.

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
```

Open `http://127.0.0.1:8501` after starting Streamlit. The dashboard runs offline after setup. [Dashboard guide](docs/DASHBOARD_GUIDE.md)

```powershell
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

## Testing and reproducibility

The full local regression run passed **118 tests**. Independent verification matched all **12 answers** and detected **19 of 19 mutations**. Two isolated builds matched 81 published artifacts byte for byte. [Local validation](reports/FINAL_VALIDATION.md)

Run these commands after configuring authorized inputs and generating the analytical outputs. The exact-byte reference used Windows, Python 3.12 and SQLite 3.49.1. Set `CHROME_PATH` to the local Chromium executable if needed for PNG exports. Methodology links to local inputs and generated reports resolve after setup.

```powershell
python scripts/generate_visualizations.py
python -m pytest -q -p no:cacheprovider
python -m scripts.verify_release
```

The [public workflow](.github/workflows/synthetic-tests.yml) uses synthetic fixtures for cleaning, SQL, independent reconstruction, experiment inference, retention and profitability. It runs without the organizer files or the analytical database. Hosted CI has yet to run.

## Project structure

| Path | Purpose |
| --- | --- |
| `app.py` | Six-page Streamlit dashboard |
| `scripts/`, `sql/`, `tests/` | Build and verification code, SQL queries and test fixtures |
| `docs/`, `reports/` | Methodology, selected aggregate evidence and screenshots |
| `zippto_night_owl_v1.1/`, `processed/` | Authorized local inputs and generated outputs, excluded from Git |

The [draft release notes](RELEASE_NOTES.md) cover the seven competition deliverables. The full answer table and one-page CFO PDF are part of the private submission. The SQL and local build regenerate the answers from authorized inputs.

## Limitations

Refund adjustments to contribution remain an accounting assumption with sensitivity results. The experiment lacks an exposure log and a documented planned allocation ratio. Observed repeat does not establish lasting habit. Profitability scenarios depend on demand response and realizable cost savings. The supplied documentation contains no data redistribution grant. [Assumptions](docs/ASSUMPTIONS.md)
