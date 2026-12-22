# Zippto Night Owl dashboard

Start from the repository root with the project's pinned dependencies available. The app uses the existing processed SQLite and P4–P8 report files. Startup reads these files locally and leaves them unchanged.

```powershell
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

Open `http://127.0.0.1:8501`. Streamlit telemetry is disabled. The app, figures and downloads work without internet access once dependencies and the repository artifacts are present.

| Page | Scope |
| --- | --- |
| Executive Overview | Published since-launch night/day economics, night waterfall and city ranking. |
| Operations | Filtered since-launch order and store-night economics with weekly and hourly views, a store-week heatmap and store-date detail. |
| Experiment | P6 intent-to-treat estimates using all 42,000 assigned users, with confidence intervals and incremental economics. |
| Customer Retention | Published cohorts, repeat frequency, mature horizons, time to second order and assigned-user effects. |
| Decision Simulator | P8 hypothetical changes to volume, AOV, costs, fees, demand and refunds for the observed network footprint. |
| Verified Answers and Data Quality | Published answers, expandable executable SQLite queries, P2 cleaning reconciliation and P5 independent checks. |

## Explore operations

- The default selection is all since-launch nights. The inclusive IST date range and optional Monday-start week intersect. Pick a city to narrow the store choices, then open the store and date ledger. Reset restores the default selection.
- Date, city and store filters retain independently scheduled store-nights, including zero-order nights. Each eligible night carries its full recorded fixed cost. Day selections carry zero night overhead. Hour or experiment-group filters show contribution before fixed costs because those dimensions do not identify the portion of operating overhead attributable to the selected orders.
- Gross AOV uses gross GMV. On-time delivery uses known on-time flags. Filtered repeat measures buyers with at least two delivered orders in the current selection. Rates with no eligible denominator display an em dash. The hours view always shows variable economics.
- The filtered summary CSV includes the active scope, exact paise and ten-thousandths-of-a-rupee operands, and the contribution basis. The store-date download reflects the displayed ledger. The verified answer download is the original P4 CSV byte for byte. Experiment and retention estimates use their published populations and follow-up windows.

## Use the simulator

Set volume, AOV, rider and fixed cost changes, then optionally add a delivery fee and choose a low, central or high demand response. The separate demand shock stresses factors beyond pricing. Refund treatment changes both the observed baseline and the scenario. P8's volume break-even uses observed unit economics under the selected refund treatment. The decision matrix shows the frozen city decisions and their later historical stability check.

Treat modeled contribution as a conditional projection. The fee response is a sensitivity calibrated to the randomized treatment contrast. The chart and decision matrix state their evidence type and scope.

## Reproduce validation

Run the following commands from the repository root while the local dashboard is running. The browser smoke script uses an installed Chromium browser and Node.js with the built-in WebSocket API, and writes screenshots to `reports/dashboard_screenshots/`. Set `CHROME_PATH` if your Chromium executable is outside the default Windows locations.

```powershell
python -m pytest -q -p no:cacheprovider
node scripts/smoke_dashboard.mjs
```
