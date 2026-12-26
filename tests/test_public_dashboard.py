import json
import re
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import PAGES
from scripts.dashboard_data import run_scenario
from streamlit_public import operations_scope


ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "public_data/dashboard.json"


@pytest.fixture(scope="module")
def payload():
    return json.loads(ARTIFACT.read_bytes())


def test_public_payload_excludes_restricted_fields(payload):
    text = ARTIFACT.read_text(encoding="utf-8")
    assert not re.search(r"\b(?:[OT]\d{7}|C\d{6}|S(?:BEN|MUM|GUR|HYD)\d{2}|R(?:BEN|MUM|GUR|HYD)\d{3})\b", text)
    assert not re.search(r'"(?:customer_id|rider_id|order_id|store_id|sql|question|curve|elapsed_seconds|ist_date)"\s*:', text)
    assert set(payload) == {"operations", "panels"}
    p = payload["panels"]
    assert len(p["answer_table.json"]["questions"]) == 12
    assert sum(len(row["results"]) for row in p["answer_table.json"]["questions"]) == 25
    assert "store_night_rows" not in p["profitability_results.json"]
    frequency = p["retention_results.json"]["behaviour"]["night_orders_per_customer"]
    assert frequency[-1] == {"night_orders": "9+", "customers": 51}
    assert sum(row["customers"] for row in frequency) == 8968
    assert min(row["customers"] for row in frequency) >= 50


def test_operations_preserve_totals_and_fixed_ledger(payload):
    operations = payload["operations"]
    night, _ = operations_scope(operations, "All", "All", "Night", None)
    assert (night.orders, night.fixed_paise, night.eligible_store_nights) == (29343, 206080000, 896)
    assert night.primary_contribution_before_fixed_q4 - 100 * night.fixed_paise == -6315134296
    day, _ = operations_scope(operations, "All", "All", "Day", None)
    assert day.orders == 144383 and day.fixed_paise == 0
    city, details = operations_scope(operations, "Bengaluru", "2026-09-28", "Night", None)
    assert city.eligible_store_nights == 28 and city.fixed_paise == 6440000
    assert len(details) == 1
    zero = {**operations, "city_weeks": [row for row in operations["city_weeks"] if row["band"] == "Day"]}
    fixed_only, _ = operations_scope(zero, "Bengaluru", "2026-09-28", "Night", None)
    assert fixed_only.orders == 0 and fixed_only.fixed_paise == 6440000
    hours, details = operations_scope(operations, "All", "All", "Night", 0)
    assert hours.orders > 0 and "fixed_paise" not in hours and details is None
    with pytest.raises(ValueError, match="full network"):
        operations_scope(operations, "Bengaluru", "All", "Night", 0)


def test_public_scenario_reproduces_verified_replay(payload):
    book = payload["panels"]["profitability_results.json"]
    baseline, modeled, _ = run_scenario(book, "primary", aov=10, rider=10, fixed=20, fee=10)
    assert baseline == -6315134296
    assert float(modeled["channel_contribution_q4"] / 10000) == pytest.approx(437154.0715, abs=.0001)


def test_all_six_pages_run_without_sqlite(monkeypatch):
    def prevent_db(*args, **kwargs):
        pytest.fail("The public dashboard attempted to open a database")

    monkeypatch.setattr(sqlite3, "connect", prevent_db)
    app = AppTest.from_file(str(ROOT / "streamlit_public.py"), default_timeout=30).run()
    for page, figures in zip(PAGES, (3, 2, 4, 3, 1, 0)):
        app.sidebar.radio(key="app_page").set_value(page).run()
        assert not app.exception
        assert app.title[0].value == page
        assert len(app.get("plotly_chart")) == figures
        if page == "Operations":
            assert len(app.get("download_button")) == 1
            app.sidebar.selectbox[3].set_value(0).run()
            assert any("before fixed costs" in note.value for note in app.info)
            assert len(app.get("plotly_chart")) == 0
            app.sidebar.selectbox[0].set_value("Bengaluru").run()
            assert app.metric[0].value == "10,070"
            assert not any(widget.label == "Network hour (IST)" for widget in app.sidebar.selectbox)
        if page == "Decision Simulator":
            initial = app.metric[1].value
            app.sidebar.slider(key="scenario_aov").set_value(10).run()
            assert app.metric[1].value != initial
        if page == "Verified Answers and Data Quality":
            assert len(app.expander) == len(app.code) == 12
            assert len(app.get("download_button")) == 1
