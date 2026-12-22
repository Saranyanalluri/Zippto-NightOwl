import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from fractions import Fraction

import pytest

from scripts import profitability_model as model
from scripts import run_profitability as p8


def unit_book(**changes):
    book = model.Economics(orders=10, gross=450000, refunds=9000, discount=10000, fee=18000, merchandise=9680000,
                           rider=58000, packaging=7000, primary=4980000, goods_margin_refund=4782000,
                           platform_funded_refund=4080000, goods_margin_refund_as_of_end=4892000, fixed=50000, nights=2)
    return replace(book, **changes)


def test_waterfall_exact_integer_reconciliation_for_every_refund_treatment():
    book = unit_book()
    waterfall = p8.waterfall(book, D(".22"))
    assert waterfall["primary"]["margin_on_gross_gmv_q4"] == 9900000
    assert waterfall["primary"]["discount_impact_q4"] == -220000
    assert waterfall["platform_funded_refund"]["refund_adjustment_q4"] == -900000
    for treatment, parts in waterfall.items():
        assert sum(value for key, value in parts.items() if key != "contribution_after_fixed_q4") == book.after(treatment)


def test_independent_break_even_equations_and_rounding():
    b = unit_book(primary=1000000, fixed=12500)
    row = model.break_even(b, "primary", D(".22"))
    assert row["required_orders_total"] == 13
    assert row["additional_orders"] == 3 and row["volume_growth_pct"] == 30
    assert row["required_orders_per_store_night"] == D("6.25")
    assert row["integer_target_orders_per_store_night"] == D("6.5")
    assert row["required_variable_inr_per_order"] == D("12.5")
    assert row["required_fee_increase_inr"] == D("2.5")
    new_aov = D(b.gross) / (b.orders * 100) + row["required_aov_increase_inr"]
    assert new_aov * b.orders * D(".22") == pytest.approx(D(b.gross) / 100 * D(".22") + D(25))
    assert D(b.fixed) / 100 - row["required_fixed_cost_reduction_inr"] == D(100)
    assert b.before() / 10000 + float(row["required_rider_total_reduction_inr"]) == b.fixed / 100
    assert Fraction(b.before(), b.orders) * 12 < b.fixed * 100 <= Fraction(b.before(), b.orders) * 13


def test_zero_negative_and_unobserved_unit_contribution():
    for margin in (0, -100):
        result = model.break_even(unit_book(primary=margin), "primary", D(".22"))
        assert result["required_orders_total"] is None
        assert result["volume_break_even_status"] == "nonpositive_unit_contribution"
        assert result["fixed_reduction_feasible_alone"] is (margin == 0)
    empty = model.Economics(nights=1, fixed=230000)
    result = model.break_even(empty, "primary", D(".22"))
    assert result["required_orders_total"] is None and result["required_fee_increase_inr"] is None
    assert result["volume_break_even_status"] == "unidentified_without_orders"
    assert model.simulate(empty, "primary", D(".22"))["channel_contribution_q4"] == -23000000
    assert model.break_even(model.Economics(), "primary", D(".22"))["required_orders_total"] == 0


def test_city_store_aggregation_includes_empty_night_and_never_allocates_fixed_to_hour():
    day = date(2026, 9, 28)
    ordered = unit_book(nights=1, fixed=230000)
    empty = model.Economics(nights=1, fixed=230000)
    nights = [p8.Night("A", "a", day, day.isoformat(), ordered), p8.Night("A", "b", day, day.isoformat(), empty),
              p8.Night("B", "c", day, day.isoformat(), ordered)]
    _, _, cities, stores, weeks = p8.group_rows(nights)
    assert sum(row["fixed_cost_paise"] for row in cities) == 690000
    assert sum(row["fixed_cost_paise"] for row in stores if row["day_group"] == "all") == 690000
    assert sum(row["orders"] for row in weeks if row["grain"] == "overall") == 20
    a = next(row for row in cities if row["city"] == "A")
    assert a["orders"] == 10 and a["store_nights"] == 2
    assert a["primary_after_fixed_q4"] == ordered.after() + empty.after()
    output = p8.hour_rows([("A", "a", 1, replace(ordered, fixed=0, nights=0))])
    assert all(row["fixed_cost_paise"] is None and row["primary_after_fixed_q4"] is None for row in output)


def test_baselines_exact_and_pricing_demands_positive_response():
    book = unit_book()
    for treatment in model.REFUNDS:
        outcome = model.simulate(book, treatment, D(".22"))
        assert outcome["channel_contribution_q4"] == book.after(treatment)
        assert outcome["projected_night_orders"] == book.orders
        assert outcome["projected_net_gmv_paise"] == book.gross - book.refunds
    with pytest.raises(ValueError, match="positive demand response"):
        model.simulate(book, "primary", D(".22"), model.Scenario(fee_inr=D(10)))
    low = model.simulate(book, "primary", D(".22"), model.Scenario(fee_inr=D(10), fee_demand_response=D(".005")))
    high = model.simulate(book, "primary", D(".22"), model.Scenario(fee_inr=D(10), fee_demand_response=D(".02")))
    assert low["projected_night_orders"] == D("9.5")
    assert high["projected_night_orders"] == 8
    assert high["projected_before_fixed_q4"] == (book.before() + 10 * 10 * 10000) * D(".8")
    assert low["remaining_fixed_q4"] == high["remaining_fixed_q4"] == book.fixed * 100
    assert low["channel_contribution_q4"] > high["channel_contribution_q4"]


def test_closure_cost_avoidability_and_recaptured_orders():
    kept = unit_book(primary=1_000_000, fixed=12500)
    removed = unit_book(primary=1_200_000, fixed=10000)
    day = unit_book(primary=2_000_000)
    pool = [(4, 10, kept, day)]
    no = model.selective_result(kept, removed, pool, "primary", D(0), D(0), D(0))
    half = model.selective_result(kept, removed, pool, "primary", D(".5"), D(".25"), D(".5"))
    assert no["delta_vs_matched_baseline_q4"] == -1_200_000
    assert half["avoided_fixed_q4"] == 500000
    assert half["recaptured_night_orders"] == 1 and half["recaptured_day_orders"] == 5
    assert half["uncaptured_orders"] == 4
    assert half["channel_contribution_q4"] == 350000
    assert half["delta_vs_matched_baseline_q4"] == 400000
    assert half["recaptured_day_contribution_q4"] == 1_000_000
    assert half["avoidability_to_match_baseline_pct"] == 10
    assert no["avoidability_to_match_baseline_pct"] == 120


def test_train_only_selection_is_frozen_even_when_holdout_ranking_flips():
    config = {**p8.DEFAULTS, "store_keep_count": 1, "city_keep_count": 1}
    dates = [date(2026, 9, 28 + day) for day in (0, 1, 2)] + [date(2026, 10, day) for day in (1, 2)]
    train = [p8.Night(city, store, day, "2026-09-28", unit_book(nights=1, primary=value))
             for city, store, value in (("A", "a", 9000000), ("B", "b", 2000000)) for day in dates]
    holdout = [p8.Night("A", "a", date(2026, 11, 2), "2026-11-02", unit_book(nights=1, primary=1000000)),
               p8.Night("B", "b", date(2026, 11, 2), "2026-11-02", unit_book(nights=1, primary=10000000))]
    policy = p8.fit_policies(train, config)["stronger_stores"]
    assert policy["retained"] == ["a"]
    kept, removed, pools = p8.partitions(holdout, policy, {})
    assert kept.before() == 1000000 and removed.before() == 10000000
    assert pools[0][0] == 0  # the closed city's orders cannot move to another city at night


def test_refund_sensitivity_changes_threshold_without_changing_volume():
    book = unit_book()
    primary = model.break_even(book, "primary", D(".22"))
    funded = model.break_even(book, "platform_funded_refund", D(".22"))
    assert funded["observed_orders"] == primary["observed_orders"] == book.orders
    assert funded["required_orders_total"] > primary["required_orders_total"]
    assert funded["required_fee_increase_inr"] > primary["required_fee_increase_inr"]


def test_full_outputs_are_deterministic_and_inputs_protected(tmp_path):
    results = p8.run(output=tmp_path)
    assert len(list(tmp_path.iterdir())) == 11
    for path in tmp_path.iterdir():
        assert p8.digest(path) == p8.digest(p8.ROOT / "reports" / path.name)
    assert results["overall"]["orders"] == 29343
    assert results["overall"]["store_nights"] == 896
    assert len(results["store_night_rows"]) == 896
    assert results["overall"]["fixed_cost_paise"] == 206080000
    assert len(results["break_even"]) == 21 * 4
    assert len(results["original_sha256"]) == 11
    with (tmp_path / "scenario_results.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == results["scenario_rows"]
    assert {"A", "B", "C", "D", "E", "F", "G", "H", "I"} == {row["family"][0] for row in rows}
