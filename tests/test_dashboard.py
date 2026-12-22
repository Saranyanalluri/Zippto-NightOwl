import csv
import io
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app import PAGES
from scripts import dashboard_data as dashboard
from scripts.verify_answers import source_hashes


@pytest.fixture
def frame():
    fields = ["customer_id", "city", "store_id", "ist_date", "week_start_ist", "ist_hour", "is_night",
              "gmv_paise", "net_gmv_paise", "primary_contribution_before_fixed_q4",
              "on_time_orders", "known_durations", "experiment_group"]
    orders = pd.DataFrame([
        ("a", "A", "S1", "2026-09-28", "2026-09-28", 0, 1, 10000, 9000, 1_000_000, 1, 1, "control"),
        ("a", "A", "S1", "2026-09-28", "2026-09-28", 1, 1, 20000, 20000, 2_000_000, 0, 1, "control"),
        ("b", "A", "S1", "2026-09-28", "2026-09-28", 9, 0, 30000, 30000, 3_000_000, 1, 1, "free_delivery"),
        ("c", "B", "S2", "2026-09-28", "2026-09-28", 2, 1, 40000, 40000, 4_000_000, 1, 1, "free_delivery"),
    ], columns=fields)
    ledger = pd.DataFrame([
        ("A", "S1", "2026-09-28", "2026-09-28", 230000),
        ("A", "S1", "2026-09-29", "2026-09-28", 230000),
        ("B", "S2", "2026-09-28", "2026-09-28", 230000),
    ], columns=["city", "store_id", "ist_date", "week_start_ist", "fixed_paise"])
    return orders, ledger


def test_filters_and_zero_order_night_keep_fixed_costs(frame):
    result = dashboard.explore(*frame, dashboard.Filters(city="A", store="S1"))
    s = result["summary"]
    assert (s["orders"], s["repeat_buyers"], s["on_time_orders"], s["known_durations"]) == (2, 1, 1, 2)
    assert s["fixed_paise"] == 460000
    assert s["eligible_store_nights"] == 2
    assert s["contribution_q4"] == 3_000_000 - 46_000_000
    empty_night = result["store_night"].set_index("ist_date").loc["2026-09-29"]
    assert empty_night.orders == 0 and empty_night.contribution_q4 == -23_000_000
    assert result["week"].orders.sum() == s["orders"]


@pytest.mark.parametrize(("change", "orders", "before"), [
    ({"hour": 1}, 1, 2_000_000),
    ({"arm": "control"}, 2, 3_000_000),
    ({"hour": 1, "arm": "free_delivery"}, 0, 0),
])
def test_narrow_filters_only_receive_variable_contribution(frame, change, orders, before):
    result = dashboard.explore(*frame, dashboard.Filters(city="A", **change))
    s = result["summary"]
    assert s["orders"] == orders
    assert s["contribution_q4"] == before
    assert s["fixed_paise"] is None and s["eligible_store_nights"] is None
    assert result["hour"].fixed_paise.isna().all()


def test_day_and_empty_date_selection(frame):
    s = dashboard.explore(*frame, dashboard.Filters(band="Day"))["summary"]
    assert s["orders"] == 1 and s["contribution_q4"] == 3_000_000 and s["fixed_paise"] == 0
    empty = dashboard.explore(*frame, dashboard.Filters(start=date(2026, 10, 5), end=date(2026, 10, 4)))
    assert empty["summary"]["orders"] == 0 and empty["summary"]["contribution_q4"] == 0
    assert empty["week"].empty and empty["store_night"].empty


def test_real_operations_baseline_matches_p8_and_ledger_counts():
    o, fixed, stores = dashboard.load_operations()
    result = dashboard.explore(o, fixed, dashboard.Filters())["summary"]
    assert (result["orders"], result["contribution_q4"], result["eligible_store_nights"]) == (29343, -6315134296, 896)
    assert dashboard.store_choices(stores, "Bengaluru") == stores.loc[stores.city.eq("Bengaluru"), "store_id"].tolist()
    assert set(dashboard.store_choices(stores, "Bengaluru")).isdisjoint(dashboard.store_choices(stores, "Mumbai"))


def test_p8_scenario_defaults_and_controls():
    p8 = dashboard.read_report("profitability_results.json")
    baseline, modeled, threshold = dashboard.run_scenario(p8, "primary")
    assert modeled["channel_contribution_q4"] == baseline == p8["overall"]["primary_after_fixed_q4"]
    assert Decimal(threshold["required_orders_per_store_night"]) > 47
    _, change, _ = dashboard.run_scenario(p8, "primary", volume=10, aov=5, rider=5, fixed=10)
    assert change["channel_contribution_q4"] > baseline
    _, high, _ = dashboard.run_scenario(p8, "primary", fee=20, response="high")
    _, low, _ = dashboard.run_scenario(p8, "primary", fee=20, response="low")
    assert high["projected_night_orders"] < low["projected_night_orders"] < modeled["projected_night_orders"]
    other, _, _ = dashboard.run_scenario(p8, "platform_funded_refund")
    assert other < baseline


def test_downloads_match_selection_and_exact_official_file(frame):
    scope = dashboard.Filters(city="A", hour=1)
    summary = dashboard.explore(*frame, scope)["summary"]
    row = next(csv.DictReader(io.StringIO(dashboard.summary_csv(scope, summary).decode())))
    assert row["hour"] == "1" and row["orders"] == "1" and row["fixed_paise"] == ""
    assert row["contribution_basis"] == "before fixed"
    official = dashboard.verified_csv()
    assert official == (dashboard.ROOT / "reports/answer_table.csv").read_bytes()
    assert b"WITH" in official


def test_app_startup_all_pages_drilldown_reset_and_answer_preservation():
    originals = source_hashes(dashboard.ROOT)
    protected = dashboard.protected_hashes()
    ui = AppTest.from_file(str(dashboard.ROOT / "app.py"), default_timeout=30).run()
    for page in PAGES:
        ui.sidebar.radio(key="app_page").set_value(page).run()
        assert not ui.exception
        assert ui.title[0].value == page
        if page == "Operations":
            ui.sidebar.selectbox(key="ops_city").set_value("Bengaluru").run()
            store = ui.sidebar.selectbox(key="ops_store")
            assert "SBEN01" in store.options and "SMUM00" not in store.options
            store.set_value("SBEN01").run()
            assert all(ui.dataframe[0].value.store_id.eq("SBEN01"))
            ui.sidebar.selectbox(key="ops_hour").set_value(0).run()
            assert any("cannot receive" in message.value for message in ui.info)
            ui.sidebar.button(key="reset_operations").click().run()
            assert ui.metric[0].value == "29,343" and not ui.exception
            ui.sidebar.selectbox(key="ops_week").set_value(date(2026, 10, 5)).run()
            assert ui.metric[0].value == "3,766"
            ui.sidebar.date_input(key="ops_dates").set_value((date(2026, 10, 5), date(2026, 10, 5))).run()
            dates = ui.dataframe[0].value.ist_date.unique().tolist()
            assert dates == ["2026-10-05"] and not ui.exception
        if page == "Decision Simulator":
            initial = ui.metric[1].value
            ui.sidebar.slider(key="scenario_volume").set_value(20).run()
            assert ui.metric[1].value != initial and not ui.exception
        if page == "Verified Answers and Data Quality":
            assert len(ui.expander) == len(ui.code) == 12
    assert originals == source_hashes(dashboard.ROOT) and protected == dashboard.protected_hashes()
