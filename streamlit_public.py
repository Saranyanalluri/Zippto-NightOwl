"""Public aggregate-only Zippto Night Owl dashboard."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

import app as local_ui
from scripts import dashboard_views as views, run_questions


ROOT = Path(__file__).resolve().parent
RELEASE_WINDOW = "28 September–22 November 2026 · IST"
METRICS = ["orders", "gmv_paise", "primary_contribution_before_fixed_q4", "on_time_orders", "known_durations"]
FIXED = ["fixed_paise", "eligible_store_nights"]
TITLES = (
    "Delivered orders", "Net GMV by city", "Night and day share", "Average order value", "On-time delivery",
    "Contribution per order", "City night contribution", "Night buyer repeat", "Refund rate",
    "Duplicates removed", "UTC source rows", "Experiment lift",
)


@st.cache_data(show_spinner=False)
def bundle():
    return json.loads((ROOT / "public_data/dashboard.json").read_text(encoding="utf-8"))


def report(name):
    return bundle()["panels"][name]


def operations_scope(payload, city, week, band, hour):
    cells = pd.DataFrame(payload["city_weeks"])
    fixed = pd.DataFrame(payload["fixed"])
    if hour is not None:
        if city != "All" or week != "All" or (band != "All" and (hour < 4) != (band == "Night")):
            raise ValueError("Hourly cells cover the full network and launch window only")
        selected = pd.DataFrame(payload["network_hours"])
        return selected.loc[selected.ist_hour.eq(hour), METRICS].sum(), None

    for column, choice in (("city", city), ("week_start_ist", week)):
        if choice != "All":
            cells = cells.loc[cells[column].eq(choice)]
            fixed = fixed.loc[fixed[column].eq(choice)]
    if band != "All":
        cells = cells.loc[cells.band.eq(band)]
    if band == "Day":
        fixed = fixed.iloc[:0]
    keys = ["city", "week_start_ist"]
    details = cells.groupby(keys)[METRICS].sum().join(fixed.groupby(keys)[FIXED].sum(), how="outer")
    details = details.fillna(0).astype("int64").reset_index()
    details["contribution_q4"] = details.primary_contribution_before_fixed_q4 - 100 * details.fixed_paise
    return details[METRICS + FIXED].sum(), details


def operations():
    st.title("Operations")
    st.caption("Public aggregate filters · city and complete IST weeks · " + RELEASE_WINDOW)
    payload = bundle()["operations"]
    cells = payload["city_weeks"]
    city = st.sidebar.selectbox("City", ["All", *sorted({row["city"] for row in cells})])
    week = st.sidebar.selectbox("Week starting (IST)", ["All", *sorted({row["week_start_ist"] for row in cells})])
    band = st.sidebar.selectbox("Daypart", ["Night", "Day", "All"])
    hour = None
    if city == week == "All":
        hours = [r["ist_hour"] for r in payload["network_hours"] if band == "All" or (r["ist_hour"] < 4) == (band == "Night")]
        hour = st.sidebar.selectbox("Network hour (IST)", [None, *hours], format_func=lambda h: "All hours" if h is None else f"{h:02d}:00")
    else:
        st.sidebar.caption("Hourly filtering is available for the complete network and launch window.")

    row, details = operations_scope(payload, city, week, band, hour)
    basis = "after fixed costs" if details is not None else "before fixed costs"
    n = int(row.orders)
    fixed = int(row.fixed_paise) if details is not None else 0
    contribution = int(row.primary_contribution_before_fixed_q4) - 100 * fixed
    location = "All cities" if city == "All" else city
    calendar = "All launch weeks" if week == "All" else f"Week of {week}"
    st.caption(f"{location} · {calendar} · {'All dayparts' if band == 'All' else band}")
    if hour is not None:
        st.info(f"{hour:02d}:00 IST across the network. Hourly results show contribution before fixed costs.")
    else:
        st.caption(f"{int(row.eligible_store_nights):,} eligible store-nights · {local_ui.currency(fixed / 100)} fixed costs in scope.")
    first = st.columns(3)
    first[0].metric("Delivered orders", f"{n:,}")
    first[1].metric("Gross GMV", local_ui.currency(row.gmv_paise / 100))
    first[2].metric("Gross AOV", local_ui.currency(row.gmv_paise / (100 * n) if n else None))
    next_row = st.columns(3)
    next_row[0].metric(f"Contribution per order {basis}", local_ui.currency(contribution / (10000 * n) if n else None))
    next_row[1].metric("On-time delivery", local_ui.fraction(row.on_time_orders, row.known_durations))
    next_row[2].metric(f"Total contribution {basis}", local_ui.currency(contribution / 10000))
    st.info("Store and daily detail, partial weeks, experiment-group filters and filtered buyer repeat stay in the authorized local dashboard. The Customer Retention page has verified repeat measures.")
    if details is not None and not details.empty:
        totals = details.groupby("week_start_ist", as_index=False).contribution_q4.sum()
        local_ui.plot(views.operations_week(totals, basis, RELEASE_WINDOW), "public_operations_week")
        local_ui.plot(views.operations_heatmap(details, basis, RELEASE_WINDOW, location="city"), "public_operations_city")
        st.caption("The CSV uses paise for GMV and fixed costs and ten-thousandths of a rupee (q4) for contribution.")
        st.download_button("Download city-week aggregates", details.assign(daypart=band).to_csv(index=False),
                           "city_week_aggregates.csv", "text/csv")
    else:
        st.dataframe(row.to_frame().T, hide_index=True)


def retention():
    st.info("The frequency chart groups nine or more orders into one bin. Per-event time-to-repeat steps stay in the authorized local dashboard.")
    local_ui.customer_retention(report, include_km=False)


def verified():
    st.title("Verified Answers and Data Quality")
    st.caption("All 12 verified results use the original study populations. Public headings summarize the organizer questions.")
    questions = report("answer_table.json")["questions"]
    download = [{"question_number": q["number"], **r} for q in questions for r in q["results"]]
    st.download_button("Download verified aggregate answers", pd.DataFrame(download).to_csv(index=False),
                       "verified_aggregate_answers.csv", "text/csv")
    for q in questions:
        number = q["number"]
        with st.expander(f"Q{number:02d} · {TITLES[number - 1]}"):
            st.dataframe(pd.DataFrame(q["results"])[["label", "display_answer", "unit"]], hide_index=True)
            st.code((ROOT / "sql" / run_questions.QUERY_FILES[number - 1]).read_text(encoding="utf-8"), language="sql")
    st.caption("The SQL is available for inspection. Running it and viewing the original question wording require the authorized local submission.")
    st.subheader("Cleaning reconciliation")
    st.dataframe(report("cleaning_reconciliation.json")["waterfall"], hide_index=True)
    checks = report("verification_results.json")["summary"]
    st.subheader("Independent verification")
    st.write(f"{checks['matched_questions']}/12 answers matched. {checks['matched_prior_checks']}/{checks['prior_checks']} supporting checks passed. "
             f"{checks['detected_mutations']}/{checks['mutations']} mutations detected.")


def main():
    st.set_page_config(page_title="Zippto Night Owl · Public dashboard", layout="wide")
    st.sidebar.title("Zippto Night Owl")
    st.sidebar.caption("Public aggregate dashboard")
    page = st.sidebar.radio("Page", local_ui.PAGES, key="app_page")
    pages = (lambda: local_ui.executive(report), operations, lambda: local_ui.experiment(report),
             retention, lambda: local_ui.decision_simulator(report), verified)
    pages[local_ui.PAGES.index(page)]()


if __name__ == "__main__":
    main()
