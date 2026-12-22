import re
import socket
from datetime import date

import pytest

from scripts import business_charts as charts
from scripts import generate_visualizations as p9
from scripts import visual_design as style


@pytest.fixture(scope="module")
def inputs():
    return p9.read_inputs(p9.ROOT)


@pytest.fixture(scope="module")
def figures(inputs):
    p3, p4, p5, p6, p7, p8, scenarios = inputs
    p9.reconcile(*inputs)
    return {item.slug: item for item in charts.build_all(p3, p4, p6, p7, p8, scenarios)}


def test_business_coverage_metadata_and_static_priorities(figures):
    assert len(figures) == 24
    assert {item.category for item in figures.values()} == {
        "Executive overview", "Operations", "Experiment", "Customer behaviour", "Decision intelligence",
    }
    assert {item.slug for item in figures.values() if item.static} == {
        "night-waterfall", "city-contribution", "primary-treatment-effect", "cohort-retention-heatmap",
        "city-break-even-growth", "scenario-profitability",
    }
    for item in figures.values():
        assert item.figure.layout.meta["evidence"] == item.kind
        assert style.KINDS[item.kind] in item.figure.layout.title.text
        assert item.note and item.source and "2026" in item.figure.layout.meta["period"]
        assert item.figure.layout.paper_bgcolor == "#ffffff"
        assert all(trace.type in {"bar", "scatter", "heatmap", "table"} for trace in item.figure.data)
    assert figures["scenario-profitability"].kind == "scenario"
    assert figures["weekly-night-contribution"].kind == "observed"


def test_waterfall_city_and_store_numeric_reconciliation(inputs, figures):
    p8 = inputs[5]
    bar = figures["night-waterfall"].figure.data[0]
    assert bar.y[-1] == style.rupees(p8["overall"]["primary_after_fixed_q4"])
    assert bar.y[5] == style.rupees(p8["overall"]["primary_before_fixed_q4"])
    assert bar.y[6] == -p8["overall"]["fixed_cost_paise"] / 100
    assert sum(bar.y[i] for i in (0, 1, 2, 3, 4, 6)) == pytest.approx(bar.y[-1])
    for slug, entries, key in (
        ("city-contribution", p8["city"], "city"),
        ("store-profitability", [row for row in p8["store"] if row["day_group"] == "all"], "store_id"),
    ):
        fig = figures[slug].figure
        series = fig.data[0]
        assert dict(zip(series.y, series.x)) == {r[key]: style.rupees(r["primary_after_fixed_q4"]) for r in entries}
        assert fig.layout.xaxis.range[0] < 0 <= fig.layout.xaxis.range[1]
    nights = figures["store-night-outcomes"].figure.data[0].y
    assert sum(nights) == 896
    assert len(figures["store-week-heatmap"].figure.data[0].y) == 16


def test_chronological_order_and_hourly_fixed_cost_exclusion(inputs, figures):
    p8 = inputs[5]
    expected = sorted((row for row in p8["weekly"] if row["grain"] == "overall"), key=lambda row: date.fromisoformat(row["week_start_ist"]))
    chart = figures["weekly-night-orders"].figure
    assert list(chart.data[0].x) == [style.date_label(row["week_start_ist"]) for row in expected]
    assert list(chart.data[0].y) == [row["orders"] for row in expected]
    assert chart.layout.yaxis.range[0] == 0
    assert list(figures["store-week-heatmap"].figure.data[0].x) == list(chart.data[0].x)
    source = p8["overall"]
    hour = figures["hourly-night-economics"].figure
    assert list(hour.data[0].x) == ["00:00", "01:00", "02:00", "03:00"]
    assert sum(hour.data[0].y) == source["orders"]
    assert sum(hour.data[1].y) == pytest.approx(style.rupees(source["primary_before_fixed_q4"]))
    assert "before fixed" in hour.layout.yaxis2.title.text
    assert hour.layout.yaxis.range[0] == hour.layout.yaxis2.range[0] == 0


def test_experiment_intervals_and_inconclusive_margin(inputs, figures):
    p6 = inputs[3]
    p = p6["primary"]
    trace = figures["primary-treatment-effect"].figure.data[0]
    for i, (lo, hi) in enumerate(((p["ci_lower"], p["ci_upper"]), p["bootstrap"]["absolute_ci_95"])):
        assert trace.x[i] - trace.error_x.arrayminus[i] == pytest.approx(lo)
        assert trace.x[i] + trace.error_x.array[i] == pytest.approx(hi)
    fees, net, cost, contribution = figures["secondary-treatment-effects"].figure.data[2].marker.symbol
    assert (fees, net, cost, contribution) == ("circle", "circle-open", "circle", "circle-open")
    econ = {row["metric"]: row["scaled_effect"] for row in p6["economics"] if row["kind"] == "incremental"}
    assert figures["incremental-economics"].figure.data[0].y[-1] == econ["primary_contribution"]
    assert "inconclusive" in figures["incremental-economics"].note


def test_retention_missing_cells_and_fixed_horizon_denominators(inputs, figures):
    p7 = inputs[4]
    cohort = figures["cohort-retention-heatmap"].figure.data
    assert len(cohort[1].z) == 8
    assert sum(value is None for row in cohort[1].z for value in row) == 28
    assert all(cohort[0].z[i][j] == 0 for i, row in enumerate(cohort[1].z) for j, v in enumerate(row) if v is None)
    assert all(value is None for value in cohort[1].z[-1])
    horizons = p7["retention"]["fixed_horizons"]
    trace = figures["fixed-horizon-repeat"].figure.data[0]
    assert list(trace.y) == [horizons[day]["rate"] for day in ("7", "14", "28")]
    assert [row[1] for row in trace.customdata] == [horizons[day]["eligible_customers"] for day in ("7", "14", "28")]
    km = figures["time-to-second-order"].figure.data[-1]
    assert list(km.x) == sorted(km.x)
    assert km.y[-1] == p7["retention"]["kaplan_meier"]["horizons"]["28"]["cumulative_repeat"]


def test_scenario_values_reconcile_and_grid_is_not_an_interval(inputs, figures):
    _, _, _, _, _, p8, scenarios = inputs
    bar = figures["scenario-profitability"].figure.data[0]
    assert bar.x[0] == style.rupees(p8["overall"]["primary_after_fixed_q4"])
    bundle = charts.select(scenarios, scenario="efficiency_bundle_anchor", refund_treatment="primary", demand_shock="0",
                           variable_cost_shock="0")
    assert bar.x[-2] == style.rupees(bundle["channel_contribution_q4"])
    grid = figures["combined-scenario-sensitivity"].figure
    assert grid.data[0].z[1][1] == style.rupees(bundle["channel_contribution_q4"])
    assert "no confidence interval" in figures["combined-scenario-sensitivity"].note
    closures = figures["fixed-cost-avoidability"].figure
    assert list(closures.data[0].x) == [0, 50, 100]
    assert len(closures.data) == 3  # the selected cities and stores coincide
    assert len(figures["city-decision-matrix"].figure.data[0].cells.values[0]) == 4


def test_offline_generation_blocks_network_and_uses_local_assets(tmp_path, monkeypatch):
    def network_disabled(*args, **kwargs):
        raise AssertionError("Network is forbidden in this test")
    monkeypatch.setattr(socket, "create_connection", network_disabled)
    monkeypatch.setattr(socket.socket, "connect", network_disabled)
    result = p9.run(output_root=tmp_path, static=False)
    assert result["charts"] == 24 and result["static_png"] == 0
    assert len(result["original_hashes"]) == 11
    assets = tmp_path / "assets/charts"
    assert len(list(assets.glob("*.html"))) == 24 and (assets / "plotly.min.js").is_file()
    individual = (assets / "city-contribution.html").read_text(encoding="utf-8")
    assert '<script charset="utf-8" src="plotly.min.js">' in individual
    gallery = (tmp_path / "reports/VISUALIZATION_GALLERY.html").read_text(encoding="utf-8")
    assert len(re.findall(r'class="plotly-graph-div"', gallery)) == 24
    assert not re.search(r"<script\b[^>]*\bsrc\s*=", gallery)
    assert "connect-src 'none'" in gallery
