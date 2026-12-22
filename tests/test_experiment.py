import csv
import hashlib
import itertools
import json
import math
from fractions import Fraction

import numpy as np
import pytest

from scripts import experiment_stats as stats
from scripts import run_experiment as p6


def week(uid, day, night, daytime, **changes):
    values = dict.fromkeys(p6.WEEKLY_COLUMNS, 0)
    values.update(night_orders=night, day_orders=daytime, total_orders=night + daytime,
                  paid_night_orders=night, **changes)
    return (uid, day, *(values[name] for name in p6.WEEKLY_COLUMNS))


def example():
    customers = [(uid, "Bengaluru", "2026-07-01") for uid in ("T1", "T2", "T3", "C1", "C2")]
    assignments = [(uid, "free_delivery" if uid.startswith("T") else "control", "2026-09-28") for uid, *_ in customers]
    return customers, assignments, [
        week("T1", "2026-09-28", 2, 1, gross_gmv=20000, primary_net_revenue=500000,
             variable_costs=2000, primary_contribution=300000, goods_margin_refund_net_revenue=480000,
             goods_margin_refund_contribution=280000, platform_funded_refund_net_revenue=450000,
             platform_funded_refund_contribution=250000, goods_margin_refund_as_of_end_net_revenue=490000,
             goods_margin_refund_as_of_end_contribution=290000, delivery_fees=1000, refunds=500),
        week("T1", "2026-10-05", 1, 0),
        week("T2", "2026-09-21", 0, 3),
        week("C1", "2026-09-28", 1, 0),
        week("C2", "2026-10-05", 0, 2),
    ]


def test_aggregation_retains_zero_users_and_separates_weeks():
    cohort = p6.aggregate_users(*example())
    treated, control = p6.arrays(cohort, p6.PRIMARY)
    assert treated.tolist() == [3, 0, 0]
    assert control.tolist() == [1, 0]
    assert cohort.pre["total_orders"][cohort.treatment].tolist() == [0, 3, 0]
    assert cohort.weekly_night[cohort.users.index("T1"), :3].tolist() == [2, 1, 0]
    assert cohort.post["total_orders"].sum() == 7
    assert p6.integrity(cohort)["arms"]["free_delivery"]["zero_any_post_launch_order_users"] == 2


def test_assignment_duplicates_and_unassigned_orders_fail_closed():
    customers, assignments, orders = example()
    with pytest.raises(ValueError, match="Duplicate"):
        p6.aggregate_users(customers, assignments + assignments[:1], orders)
    with pytest.raises(ValueError, match="without an assignment"):
        p6.aggregate_users(customers, assignments, orders + [week("other", "2026-09-28", 1, 0)])
    with pytest.raises(ValueError, match="coverage"):
        p6.aggregate_users(customers, assignments[:-1], orders)


def test_welch_unequal_sample_sizes_independent_reference():
    t, c = np.array([3, 4, 5, 6, 8]), np.array([1, 2, 3, 5])
    result = stats.difference(t, c)
    reference = stats.independent_welch(t, c)
    relative = stats.relative_lift(result)
    assert result["effect"] == pytest.approx(2.45)
    assert result["standard_error"] == pytest.approx(math.sqrt(np.var(t, ddof=1) / 5 + np.var(c, ddof=1) / 4))
    assert [result["ci_lower"], result["ci_upper"]] == pytest.approx(reference["ci_95"])
    assert result["p_value"] == pytest.approx(reference["p_value"])
    assert result["df"] == pytest.approx(reference["df"])
    assert relative["percent"] == pytest.approx(100 * (5.2 / 2.75 - 1))
    assert [relative["ci_lower_percent"], relative["ci_upper_percent"]] == pytest.approx(reference["relative_ci_95_percent"])
    assert stats.check_secondary_welch(t > 3, c > 3, stats.difference(t > 3, c > 3))


def test_zero_control_and_constant_outcomes_are_explicit():
    result = stats.relative_lift(stats.difference([0, 0, 1], [0, 0]))
    assert result["percent"] is None and result["reason"] == "nonpositive control mean"
    zero = np.array([False, False, False])
    constant = stats.difference(zero, zero)
    assert constant["p_value"] is None and stats.check_secondary_welch(zero, zero, constant)
    bootstrap = stats.bootstrap_night_orders([1, 0], [0, 0], replicates=100, seed=2)
    assert bootstrap["undefined_relative_replicates"] == 100 and bootstrap["relative_ci_95_percent"] == [None, None]


def test_reproducible_histogram_bootstrap_matches_exact_user_resampling():
    t, c = [0, 2], [1, 2]
    first = stats.bootstrap_night_orders(t, c, replicates=16000, seed=199, batch_size=64)
    assert first == stats.bootstrap_night_orders(t, c, replicates=16000, seed=199, batch_size=64)
    exact = [(np.mean(a) - np.mean(b), 100 * (np.mean(a) / np.mean(b) - 1))
             for a in itertools.product(t, repeat=len(t)) for b in itertools.product(c, repeat=len(c))]
    a, r = zip(*exact)
    # The enumerated outcomes are the exact discrete distribution. Linear
    # interpolation over its small support would create spurious fractional bounds.
    assert first["absolute_ci_95"] == list(np.percentile(a, [2.5, 97.5], method="inverted_cdf"))
    assert first["relative_ci_95_percent"] == list(np.percentile(r, [2.5, 97.5], method="inverted_cdf"))
    assert first["absolute_standard_error"] == pytest.approx(np.std(a), abs=0.02)


def test_srm_and_holm_against_hand_calculation():
    srm = stats.sample_ratio_mismatch(60, 40, 0.5)
    assert srm["chi_square"] == 4
    assert srm["p_value"] == pytest.approx(math.erfc(math.sqrt(2)))
    assert stats.sample_ratio_mismatch(60, 40, 0.6)["p_value"] == 1
    assert stats.holm([0.04, 0.01, 0.03, None]) == pytest.approx([0.09, 0.04, 0.09, None])


def test_cannibalization_and_incremental_economics_scale_means_not_totals():
    cohort = p6.aggregate_users(*example())
    primary = stats.difference(*p6.arrays(cohort, p6.PRIMARY))
    names = (p6.PRIMARY, *p6.SECONDARY)
    result = {name: stats.difference(*p6.arrays(cohort, name)) for name in names}
    economics = {row["metric"]: row for row in p6.make_economics(cohort, result, primary)}
    expected_night = (Fraction(3, 3) - Fraction(1, 2)) * 3
    expected_day = (Fraction(1, 3) - Fraction(2, 2)) * 3
    assert economics["night_orders"]["scaled_effect"] == float(expected_night)
    assert economics["day_orders"]["scaled_effect"] == float(expected_day)
    assert economics["total_orders"]["scaled_effect"] == pytest.approx(float(expected_night + expected_day))
    assert economics["gross_gmv"]["scaled_effect"] == pytest.approx(200)
    assert economics["primary_contribution"]["scaled_effect"] == 30
    assert economics["goods_margin_refund_contribution"]["scaled_effect"] == 28
    assert economics["platform_funded_refund_contribution"]["scaled_effect"] == 25
    assert economics["goods_margin_refund_as_of_end_contribution"]["scaled_effect"] == pytest.approx(29)
    # Even an enormous shared overhead held elsewhere cannot enter arm economics.
    assert not any("fixed" in name for name in economics)
    assert economics["primary_contribution_per_incremental_night_order"]["estimate"] is None


def test_delta_ratio_uses_within_user_covariance_and_guard():
    t, c = np.array([2, 3, 4, 5, 6]), np.array([0, 1, 1, 1, 2, 1])
    denominator = stats.difference(t, c)
    assert denominator["ci_lower"] > 0
    ratio = stats.ratio_of_effects(-10 * t, -10 * c, t, c, denominator)
    assert ratio["estimate"] == pytest.approx(-10)
    assert ratio["standard_error"] == pytest.approx(0)
    assert ratio["ci_lower"] == pytest.approx(-10)


def test_end_to_end_matches_q12_and_reproduces_outputs(tmp_path):
    result = p6.run(output=tmp_path)
    expected = {"EXPERIMENT_READOUT.md", "experiment_results.json", "experiment_metrics.csv",
                "experiment_economics.csv", "experiment_balance.csv"}
    assert {path.name for path in tmp_path.iterdir()} == expected
    for name in expected:
        assert hashlib.sha256((tmp_path / name).read_bytes()).digest() == hashlib.sha256(
            (p6.ROOT / "reports" / name).read_bytes()).digest()
    p = result["primary"]
    assert p["exact_q12_reconciliation"] is True
    assert (p["treatment_n"], p["control_n"]) == (21098, 20902)
    assert p["bootstrap"]["replicates"] >= 10000
    assert result["independent_secondary_welch_checks"] == 12
    assert result["shared_night_overhead"] == {"fixed_cost_paise": 206080000, "eligible_store_nights": 896, "allocated_to_arms": False}
    with (tmp_path / "experiment_economics.csv").open(encoding="utf-8", newline="") as stream:
        fixed = [row for row in csv.DictReader(stream) if row["kind"] == "shared_overhead"]
    assert len(fixed) == 1 and fixed[0]["scaled_effect"] == "" and float(fixed[0]["shared_amount"]) == 2060800
    output = json.loads((tmp_path / "experiment_results.json").read_text(encoding="utf-8"))
    assert output["integrity"]["documented_randomization_ratio"] is None
