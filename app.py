"""Zippto Night Owl P10 local dashboard."""

from datetime import timedelta

import pandas as pd
import streamlit as st

from scripts import business_charts as charts, dashboard_data as data, dashboard_views as views, visual_design as viz


PAGES = (
    "Executive Overview", "Operations", "Experiment", "Customer Retention",
    "Decision Simulator", "Verified Answers and Data Quality",
)
ALL = "All"
REFUNDS = {
    "Primary accounting": "primary",
    "22% refund reversal": "goods_margin_refund",
    "Full platform-funded refund": "platform_funded_refund",
    "22% reversal through study end": "goods_margin_refund_as_of_end",
}
PLOT = {"displaylogo": False, "displayModeBar": False, "scrollZoom": False}


@st.cache_data(show_spinner=False)
def report(name, signature):
    return data.read_report(name)


def get(name):
    return report(name, data.fingerprint(data.ROOT / "reports" / name))


@st.cache_resource(show_spinner=False)
def operating_input(signature):
    return data.load_operations()


@st.cache_data(show_spinner=False, max_entries=48)
def operating_view(signature, scope):
    orders, ledger, _ = operating_input(signature)
    return data.explore(orders, ledger, scope)


def plot(figure, key):
    st.plotly_chart(figure, width="stretch", theme=None, config=PLOT, key=key)


def chosen(descriptors, names, prefix):
    for item in descriptors:
        if item.slug in names:
            plot(item.figure, f"{prefix}-{item.slug}")


def currency(value):
    return "—" if value is None else viz.inr(value, compact=True)


def fraction(numerator, denominator):
    return f"{numerator / denominator:.2%}" if denominator else "—"


def executive(get=get):
    st.title("Executive Overview")
    st.caption("Verified launch window · 28 September–22 November 2026 IST")
    p3, p4, p8 = (get(name) for name in ("financial_reconciliation.json", "answer_table.json", "profitability_results.json"))
    historical = p8["overall"]
    cards = st.columns(3)
    cards[0].metric("Night orders", f"{historical['orders']:,}")
    cards[1].metric("Night contribution after fixed costs", currency(historical["primary_after_fixed_q4"] / 10000))
    cards[2].metric("Day contribution after fixed costs", currency(p3["post_launch"]["day"]["primary_contribution_after_fixed_q4"] / 10000))
    st.warning("Night variable contribution did not cover the store-night ledger. The experiment’s margin effect remains inconclusive after multiplicity adjustment.")
    chosen(charts.executive(p3, p4, p8), {"night-day-kpis", "night-waterfall", "city-contribution"}, "executive")


def reset_operations():
    st.session_state.update(ops_dates=(data.LAUNCH, data.LAST_DAY), ops_week=None,
                            ops_city=ALL, ops_store=ALL, ops_band="Night", ops_hour=None, ops_arm=ALL)


def reset_widget(name, value):
    st.session_state[name] = value


def filters(stores):
    st.sidebar.divider()
    st.sidebar.subheader("Operations filters")
    st.sidebar.button("Reset filters", on_click=reset_operations, key="reset_operations")
    days = st.sidebar.date_input("Date range (IST)", (data.LAUNCH, data.LAST_DAY), min_value=data.LAUNCH,
                                 max_value=data.LAST_DAY, key="ops_dates")
    weeks = [data.LAUNCH + timedelta(weeks=i) for i in range(8)]
    week = st.sidebar.selectbox("Week starting", [None, *weeks],
                                format_func=lambda value: value.strftime("%d %b") if value else "All weeks", key="ops_week")
    city = st.sidebar.selectbox("City", [ALL, *stores.city.unique()], key="ops_city",
                                on_change=reset_widget, args=("ops_store", ALL))
    city = None if city == ALL else city
    store = st.sidebar.selectbox("Store", [ALL, *data.store_choices(stores, city)], key="ops_store")
    band = st.sidebar.selectbox("Daypart", ["Night", "Day", "All dayparts"], key="ops_band",
                                on_change=reset_widget, args=("ops_hour", None))
    hour = st.sidebar.selectbox("Placement hour (IST)", [None, *data.hour_choices(band)],
                                format_func=lambda value: "All hours" if value is None else f"{value:02d}:00", key="ops_hour")
    arm = st.sidebar.selectbox("Experiment group", [ALL, *data.ARMS], key="ops_arm")
    if len(days) != 2:
        return None
    start, end = days
    if week:
        start, end = max(start, week), min(end, week + timedelta(days=6))
    return data.Filters(start, end, city, None if store == ALL else store, band, hour, None if arm == ALL else arm)


def operations():
    st.title("Operations")
    st.caption("Filtered exploration. Verified answers retain their original populations.")
    signature = tuple(data.fingerprint(path) for path in data.paths())
    _, _, stores = operating_input(signature)
    scope = filters(stores)
    if scope is None:
        st.info("Select a start and end date to view operations.")
        return
    selected = operating_view(signature, scope)
    row = selected["summary"]
    period = f"{scope.start:%d %b}–{scope.end:%d %b %Y} · IST" if scope.start <= scope.end else "No intersecting dates · IST"
    basis = "after fixed costs" if scope.fixed_supported else "before fixed costs"
    st.caption(f"{period} · {scope.band} · {scope.city or 'All cities'} · {scope.store or 'All stores'}")
    if not scope.fixed_supported:
        st.info("Contribution before fixed costs is shown. Hour and experiment-group selections cannot receive defensible store-night overhead allocations.")
    elif scope.band == "Day":
        st.info("The day selection carries no night overhead.")
    else:
        st.caption(f"{row['eligible_store_nights']:,} eligible store-nights · {currency(row['fixed_paise'] / 100)} fixed costs, including any zero-order nights.")
    n = row["orders"]
    t = st.columns(3)
    t[0].metric("Delivered orders", f"{n:,}")
    t[1].metric("Gross GMV", currency(row["gmv_paise"] / 100))
    t[2].metric("Gross AOV", currency(row["gmv_paise"] / (100 * n) if n else None))
    t = st.columns(3)
    t[0].metric(f"Contribution per order {basis}", currency(row["contribution_q4"] / (10000 * n) if n else None))
    t[1].metric("On-time delivery", fraction(row["on_time_orders"], row["known_durations"]))
    t[2].metric("Filtered buyer repeat", fraction(row["repeat_buyers"], row["buyers"]))
    st.caption(f"Total contribution {basis} {currency(row['contribution_q4'] / 10000)}. "
               "Repeat uses buyers with at least two deliveries within this selection. On-time uses delivered orders with a recorded on-time flag. AOV uses gross GMV.")
    st.download_button("Download filtered summary", data.summary_csv(scope, row), "operations_summary.csv", "text/csv", key="operations_download")
    if not n:
        st.warning("No delivered orders match this selection. Applicable fixed costs remain visible.")
    if not selected["week"].empty:
        plot(views.operations_week(selected["week"], basis, period), "ops_week_plot")
    if not selected["store_week"].empty:
        plot(views.operations_heatmap(selected["store_week"], basis, period), "ops_heatmap")
    detail = selected["store_night"].copy()
    st.subheader("Store and date drill-down")
    if detail.empty:
        st.caption("No store-date rows are available for these filters.")
    else:
        if scope.store:
            st.caption(f"{scope.store} · {len(detail):,} store-date rows")
        else:
            st.caption("Choose a city, then a specific store in the sidebar to narrow this ledger.")
        detail["gross_gmv_inr"] = detail.gmv_paise / 100
        detail["aov_inr"] = detail.gross_gmv_inr.div(detail.orders.where(detail.orders.ne(0)))
        detail["on_time_share"] = detail.on_time_orders.div(detail.known_durations.where(detail.known_durations.ne(0)))
        detail["fixed_inr"] = detail.fixed_paise / 100
        detail["contribution_inr"] = detail.contribution_q4 / 10000
        columns = ["city", "store_id", "ist_date", "orders", "gross_gmv_inr", "aov_inr", "on_time_share"]
        if scope.fixed_supported:
            columns.append("fixed_inr")
        columns.append("contribution_inr")
        st.dataframe(detail[columns], width="stretch", hide_index=True, key="ops_ledger",
                     column_config={"on_time_share": st.column_config.NumberColumn("On-time share", format="percent"),
                                    "contribution_inr": st.column_config.NumberColumn(f"Contribution {basis} (INR)", format="%.2f")})
        st.download_button("Download store-date detail", detail[columns].to_csv(index=False), "operations_store_dates.csv", "text/csv", key="detail_download")
    with st.expander("Hourly variable economics"):
        hour = selected["hour"].copy()
        hour["before_fixed_inr"] = hour.primary_contribution_before_fixed_q4 / 10000
        st.dataframe(hour[["ist_hour", "orders", "before_fixed_inr"]], hide_index=True, width="stretch")


def experiment(get=get):
    st.title("Experiment")
    st.caption("Verified P6 assignment population · all 42,000 users · filters unavailable for this inference")
    results = get("experiment_results.json")
    p = results["primary"]
    lift = p["relative_lift"]
    cards = st.columns(3)
    cards[0].metric("Relative night-order lift", f"{lift['percent']:.2f}%")
    cards[1].metric("95% relative-lift interval", f"{lift['ci_lower_percent']:.2f}% to {lift['ci_upper_percent']:.2f}%")
    cards[2].metric("Two-sided primary p-value", f"{p['p_value']:.2g}")
    st.info("All assigned users remain in the denominators. Exposure logs and the planned allocation ratio are unavailable. "
            "Financial contribution is before shared fixed costs and is inconclusive after Holm adjustment.")
    chosen(charts.experimental(results), {"assigned-night-order-rates", "primary-treatment-effect", "secondary-treatment-effects", "incremental-economics"}, "experiment")


def customer_retention(get=get, *, include_km=True):
    st.title("Customer Retention")
    st.caption("Verified P7 cohorts · original follow-up and assignment windows · filters unavailable for these estimates")
    results = get("retention_results.json")
    values = results["behaviour"]
    cards = st.columns(3)
    cards[0].metric("Night buyers", f"{values['unique_night_customers']:,}")
    cards[1].metric("Official Q8 night repeat", f"{values['repeat_rate_q8']:.2%}")
    cards[2].metric("Multi-week night buyers", f"{values['multiple_night_week_customers']:,}")
    chosen(charts.customers(results, include_km=include_km), {"cohort-retention-heatmap", "fixed-horizon-repeat", "night-order-frequency", "time-to-second-order"}, "retention")
    st.subheader("Retention by assignment")
    rows = pd.DataFrame(row for row in results["experiment"] if row["scope"] == "assigned_itt")
    st.dataframe(rows[["metric", "treatment_n", "control_n", "effect", "ci_lower", "ci_upper", "holm_p_value"]],
                 hide_index=True, width="stretch", key="retention_itt")
    st.caption("Effects are probabilities except for active purchasing weeks, which are measured in weeks. Buyer-only retention is descriptive and can reflect post-assignment selection.")


def decision_simulator(get=get):
    st.title("Decision Simulator")
    st.caption("Hypothetical P8 scenario replay · observed eight-week network footprint")
    p8 = get("profitability_results.json")
    with st.sidebar:
        st.divider()
        st.subheader("Scenario controls")
        volume = st.slider("Order volume change (%)", -50, 100, 0, key="scenario_volume")
        aov = st.slider("AOV change (%)", -30, 100, 0, key="scenario_aov")
        rider = st.slider("Rider cost reduction (%)", 0, 50, 0, key="scenario_rider")
        fixed = st.slider("Fixed cost reduction (%)", 0, 100, 0, key="scenario_fixed")
        fee = st.slider("Additional fee (INR/order)", 0, 50, 0, key="scenario_fee")
        response = st.selectbox("Fee demand response", ["low", "anchor", "high"], index=1, key="scenario_response")
        demand = st.slider("Independent demand shock (%)", -30, 30, 0, key="scenario_demand")
        refund = st.selectbox("Refund treatment", list(REFUNDS), key="scenario_refund")
    treatment = REFUNDS[refund]
    baseline, modeled, threshold = data.run_scenario(
        p8, treatment, volume=volume, aov=aov, rider=rider, fixed=fixed, fee=fee, response=response, demand=demand,
    )
    contribution = modeled["channel_contribution_q4"]
    cards = st.columns(3)
    cards[0].metric("Observed baseline contribution", currency(baseline / 10000))
    cards[1].metric("Modeled scenario contribution", currency(contribution / 10000))
    cards[2].metric("Modeled change vs baseline", currency((contribution - baseline) / 10000))
    st.caption(f"Exact modeled contribution {viz.inr(contribution / 10000)} · {modeled['projected_night_orders']:,.2f} modeled orders · "
               f"{modeled['pricing_demand_retention']:.1%} pricing retention before other demand changes.")
    plot(views.scenario_comparison(baseline, contribution), "scenario_compare")
    st.subheader("Break-even at observed unit economics")
    number = threshold["required_orders_per_store_night"]
    target = f"{float(number):.2f}" if number is not None else "Unavailable"
    st.write(f"Required **{target} orders per eligible store-night** versus **{float(p8['overall']['avg_orders_per_store_night']):.2f} observed** under the selected refund treatment.")
    st.caption("This is P8’s standalone volume threshold with observed unit economics held fixed. Scenario changes are shown in the comparison above.")
    city = pd.DataFrame(row for row in p8["decisions"] if row["grain"] == "city")
    st.subheader("City decision matrix")
    st.dataframe(city[["city", "train_action", "holdout_same_rule_action"]], hide_index=True, width="stretch", key="scenario_decisions")
    st.caption("City actions use the frozen P8 training rule. The holdout column is a historical cross-check.")


def verified():
    st.title("Verified Answers and Data Quality")
    st.caption("Published P4 answers and P5 checks · official populations · exploration filters unavailable")
    answers = get("answer_table.json")["questions"]
    st.download_button("Download official answers (CSV)", data.verified_csv(), "answer_table.csv", "text/csv", key="verified_download")
    for question in answers:
        with st.expander(f"Q{question['number']:02d} · {question['question']}"):
            st.dataframe(pd.DataFrame([[row["label"], row["display_answer"], row["unit"]] for row in question["results"]],
                                     columns=["Result", "Verified answer", "Unit"]), hide_index=True, width="stretch")
            st.caption(question["population"])
            st.code(question["sql"], language="sql")
    st.subheader("Cleaning reconciliation")
    st.dataframe(get("cleaning_reconciliation.json")["waterfall"], hide_index=True, width="stretch",
                 key="verified_cleaning")
    st.subheader("Independent verification")
    result = get("verification_results.json")["summary"]
    st.write(f"{result['matched_questions']}/12 questions matched exactly. "
             f"{result['matched_prior_checks']}/{result['prior_checks']} supporting checks passed. "
             f"{result['detected_mutations']}/{result['mutations']} analytical mutations detected.")


def main():
    st.set_page_config(page_title="Zippto Night Owl", layout="wide", initial_sidebar_state="expanded")
    st.sidebar.title("Zippto Night Owl")
    page = st.sidebar.radio("Page", PAGES, key="app_page")
    if page != "Operations":
        st.sidebar.caption("Exploratory filters are available on Operations. This page uses its stated validated scope.")
    actions = (executive, operations, experiment, customer_retention, decision_simulator, verified)
    actions[PAGES.index(page)]()


if __name__ == "__main__":
    main()
