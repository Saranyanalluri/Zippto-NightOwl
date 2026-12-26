# Public Streamlit deployment

The public dashboard starts on a checkout containing the single generated bundle `public_data/dashboard.json`. It requires no organizer files, SQLite databases, local reports outside the bundle, package archives, API calls or Streamlit secrets. The authorized dashboard remains available through `app.py` after the original local setup.

## Public bundle and page coverage

| Page | Aggregate inputs and scope |
| --- | --- |
| Executive Overview | Night/day financial totals, verified AOV and on-time values, city contribution and the primary waterfall. |
| Operations | Disjoint city × whole IST week × daypart totals and eligible cost ledger by city-week. Network-level hours are separately available for the full date window with variable contribution only. Store and calendar-day detail, partial weeks, arm filters and filtered buyer repeat stay local. |
| Experiment | Assignment denominators, treatment estimates, uncertainty and selected incremental economics at the established population scope. |
| Customer Retention | Pooled weekly cohorts, complete-window horizons, frequency buckets and assignment effects. Counts from nine or more orders are pooled. Per-event Kaplan–Meier steps stay local. |
| Decision Simulator | Network economics, rolled-up pricing sensitivities, refund and volume thresholds and city decisions. The existing simulator calculates all eight controls without store-night rows. |
| Verified Answers and Data Quality | Exact verified display values and units for all 12 answers, summarized headings, tracked SQL, cleaning waterfall and independent check counts. The original answer file and execution database stay local. |

The export projects only the fields each page uses. Operations applies a minimum of 50 distinct buyers per released cell. Pooled retention cells and their observed complements must pass the same floor. The payload excludes record identifiers, store IDs, daily operational detail, individual event times, raw examples, row-level estimates and copied organizer question wording. The floor is a conservative release check. It does not establish anonymization or override competition terms.

From the authorized workspace only, regenerate the bundle with `python -B -m scripts.build_public_dashboard`. The exporter checks frozen input hashes and rolls up operations already computed by the financial pipeline. It reads experiment and retention results without rerunning their analyses. Review changes to the projected public data before publication. Organizer redistribution terms still govern both the inputs and anything the organizer restricts about derived results.

## Local launch and tests

```powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_public.py --server.address 127.0.0.1 --server.port 8501
python -B -m pytest -q -p no:cacheprovider tests/test_public_dashboard.py
```

The test command can be run in a second terminal or without running the server. The existing root `requirements.txt` pins the runtime dependencies and `.streamlit/config.toml` carries the shared theme, headless mode and disabled usage statistics.

## Community Cloud settings

1. After organizer review where required, authorize and publish only the inspected source changes and `public_data/dashboard.json`. Confirm the remote repository, its visibility, its creation timestamp and the branch tip before publishing.
2. In [Streamlit Community Cloud](https://share.streamlit.io/), choose `Saranyanalluri/Zippto-NightOwl`, the approved branch (`main` if published there), and `streamlit_public.py` as the main file. Set Python **3.12** in Advanced settings. Leave Secrets blank. [Streamlit deployment instructions](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)
3. After deployment is separately authorized, open the live link as a viewer. Check all six pages, city/week and network-hour filtering, the decision simulator, and both aggregate downloads before submitting the URL. The full authorized report and CFO memo remain separate competition deliverables.
