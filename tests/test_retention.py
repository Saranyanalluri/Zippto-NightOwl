import csv
import json
from datetime import date, datetime

import pytest

from scripts import retention_analysis as r
from scripts import run_retention as runner


def order(oid, uid, stamp, *, promo=None, discount=0, fee=1200, gross=10000):
    local = datetime.fromisoformat(stamp)
    return r.Order(oid, uid, local, local.hour < 4, gross, 120, 50000, promo, discount, fee)


@pytest.fixture
def histories():
    treatment = [("T1", "free_delivery"), ("T2", "free_delivery"), ("T3", "free_delivery")]
    control = [(uid, "control") for uid in ("C1", "C2", "C3", "C4")]
    rows = [
        order("r", "T1", "2026-10-05 01:00:00", fee=0),
        order("b", "T1", "2026-09-28 00:10:00", promo="NIGHT15", discount=1000, fee=0),
        order("a", "T1", "2026-09-28 00:10:00", fee=0),
        order("day", "T1", "2026-09-29 12:00:00"),
        order("late", "T2", "2026-11-20 02:00:00", fee=0),
        order("c1-a", "C1", "2026-10-05 01:00:00"),
        order("c1-b", "C1", "2026-10-12 01:00:00"),
        order("c2-a", "C2", "2026-11-16 00:00:00"),
        order("c3-a", "C3", "2026-10-01 03:00:00"),
        order("t3-day", "T3", "2026-09-30 04:00:00"),
        order("t3-pre", "T3", "2026-09-25 01:00:00"),
    ]
    rows += [order(f"pre-{day}", "T1", f"2026-09-{day:02d} 12:00:00") for day in (16, 18, 20, 22)]
    return r.collect_histories(treatment + control, rows)


def test_cohort_assignment_same_timestamp_and_unique_customers(histories):
    buyer = histories["T1"]
    assert buyer.cohort_week == date(2026, 9, 28)
    assert [order.order_id for order in buyer.nights] == ["a", "b", "r"]
    assert r.observed_second_times([buyer]) == [0]
    assert len(buyer.night_weeks) == 2
    assert r.post_segment(buyer) == "mixed"
    assert r.post_segment(histories["T3"]) == "day_only"
    assert r.post_segment(histories["C4"]) == "no_observed_post_launch_orders"
    overall = r.analyze(histories)["behaviour"]
    assert overall["unique_night_customers"] == 5 and overall["repeat_night_customers"] == 2
    assert overall["multiple_night_week_customers"] == 2
    assert overall["night_orders"] == 8 and overall["consecutive_night_gaps"]["count"] == 3


def test_fixed_horizon_boundaries_and_inactivity_are_distinct(histories):
    assert r.horizon_status(histories["T1"], 7) is True
    assert r.horizon_status(histories["C1"], 7) is True  # inclusive event deadline
    assert r.horizon_status(histories["C2"], 7) is None  # deadline equals end-exclusive limit
    assert r.horizon_status(histories["C3"], 28) is False
    assert r.horizon_status(histories["T2"], 7) is None
    buyers = [history for history in histories.values() if history.nights]
    assert r.horizon_metrics(buyers, 7) == {"eligible_customers": 3, "retained_customers": 2, "rate": 2/3}


def test_calendar_cohorts_preserve_inactivity_and_missing_followup(histories):
    rows = r.cohort_rows([history for history in histories.values() if history.nights])
    index = {(row["cohort_week_start_ist"], row["week_offset"]): row for row in rows
             if row["arm"] == "all" and row["metric"] == "calendar_week_retention"}
    assert index["2026-09-28", 1]["retained_customers"] == 1
    assert index["2026-09-28", 2]["retained_customers"] == 0
    assert index["2026-09-28", 2]["observable"] is True
    assert index["2026-11-16", 1]["rate"] is None
    assert index["2026-11-16", 1]["eligible_customers"] == 0
    assert index["2026-11-16", 1]["retained_customers"] is None


def test_kaplan_meier_right_censor_and_tied_event_order():
    end = datetime(2026, 10, 11)
    histories = r.collect_histories(
        [("A", "control"), ("B", "control"), ("C", "free_delivery")],
        [order("1", "A", "2026-10-02 00:00:00"), order("2", "A", "2026-10-04 00:00:00"),
         order("3", "B", "2026-10-09 00:00:00"),
         order("4", "C", "2026-10-02 00:00:00"), order("5", "C", "2026-10-06 00:00:00")],
    )
    curve = r.kaplan_meier(list(histories.values()), end)
    first, last = curve["curve"]
    assert first["elapsed_seconds"] == 2 * r.DAY_SECONDS
    assert (first["at_risk"], first["second_orders"], first["censored"]) == (3, 1, 1)
    assert first["cumulative_repeat"] == pytest.approx(1/3)
    assert first["ci_lower"] < first["cumulative_repeat"] < first["ci_upper"]
    assert last["at_risk"] == 1 and last["cumulative_repeat"] == 1
    assert curve["median_elapsed_seconds"] == 4 * r.DAY_SECONDS
    assert curve["right_censored"] == 1 and curve["horizons"]["7"] is None


def test_assignment_denominators_and_conditional_rows_remain_separate(histories):
    results = r.experiment_retention(histories)
    assigned = {row["metric"]: row for row in results if row["scope"] == "assigned_itt"}
    assert len(assigned) == 4
    assert all((row["treatment_n"], row["control_n"]) == (3, 4) for row in assigned.values())
    assert assigned["at_least_two_night_orders"]["treatment_numerator"] == 1
    assert assigned["night_orders_in_multiple_weeks"]["control_numerator"] == 1
    assert assigned["any_night_order_final_two_weeks"]["treatment_numerator"] == 1
    assert assigned["total_active_purchasing_weeks"]["treatment_numerator"] == 4
    assert assigned["at_least_two_night_orders"]["holm_p_value"] >= assigned["at_least_two_night_orders"]["p_value"]
    buyer = next(row for row in results if row["scope"] != "assigned_itt" and row["metric"] == "at_least_two_night_orders")
    assert (buyer["treatment_n"], buyer["control_n"]) == (2, 3)
    assert "p_value" not in buyer


def test_promo_discount_and_fee_waiver_are_separate():
    stamp = "2026-09-28 01:00:00"
    cases = [
        (order("a", "T1", stamp, fee=0), ("none_recorded", "0%", "zero_fee")),
        (order("b", "T1", stamp, promo="NIGHT15", discount=1000), ("NIGHT15", "over 0% to 10%", "positive_fee")),
        (order("c", "T1", stamp, discount=2000, fee=0), ("none_recorded", "over 10% to 20%", "zero_fee")),
        (order("d", "T1", stamp, promo="OTHER", discount=2001), ("OTHER", "over 20%", "positive_fee")),
    ]
    for value, classification in cases:
        assert r.promotional_class(value) == classification
    measures = r.promotion_counts([row for row, _ in cases])
    assert measures["promo_code_orders"] == measures["zero_fee_orders"] == 2
    assert measures["positive_discount_orders"] == 3
    assert measures["any_recorded_incentive_orders"] == 4


def test_pre_launch_segments_and_customer_money(histories):
    assert r.pre_segment(0) == "no_observed_pre_launch_orders"
    assert r.pre_segment(3) == "previously_infrequent"
    assert r.pre_segment(4) == "previously_frequent"
    segments = {row["pre_segment"]: row for row in r.pre_behaviour(histories)}
    assert segments["previously_frequent"]["repeat_night_customers"] == 1
    assert segments["previously_infrequent"]["night_customers"] == 0
    assert segments["no_observed_pre_launch_orders"]["assigned_users"] == 5
    row = r.customer_row("T1", histories["T1"])
    assert row["night_gross_gmv_paise"] == 30000 and row["post_gross_gmv_paise"] == 40000
    assert row["night_refund_paise"] == 360 and row["night_contribution_before_fixed_q4"] == 150000
    assert row["time_to_second_or_censor_seconds"] == 0 and row["second_night_order_observed"] is True


def test_duplicate_canonical_events_fail_closed():
    event = order("repeat_id", "u", "2026-09-28 01:00:00")
    with pytest.raises(ValueError, match="Duplicate canonical order"):
        r.collect_histories([("u", "free_delivery")], [event, event])


def test_p7_end_to_end_reconciles_q8_and_is_reproducible(tmp_path):
    result = runner.run(output=tmp_path)
    q8 = result["validation"]["q8_exact"]
    assert (q8["numerator"], q8["denominator"]) == (7687, 8968)
    assert result["assigned_users"] == 42000
    assert len(result["input_hashes"]["original"]) == 11
    assert result["validation"]["p6_assigned_repeat_rate_matches"] is True
    assert result["retention"]["kaplan_meier"]["right_censored"] == 1281
    assert sum(row["new_night_customers"] for row in result["weekly"] if row["arm"] == "all") == 8968
    assert len(list(tmp_path.iterdir())) == 6
    for path in tmp_path.iterdir():
        assert runner.digest(path) == runner.digest(runner.ROOT / "reports" / path.name)
    with (tmp_path / "customer_segments.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        assert len({row["customer_id"] for row in reader}) == 42000
