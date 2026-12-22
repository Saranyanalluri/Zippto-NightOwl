import csv
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
import pytest

from scripts import audit_data_quality as dq


@pytest.mark.parametrize(
    ("raw", "family", "expected", "rollover", "post_launch", "night"),
    [
        ("2026-09-27T18:29:59Z", "UTC", "2026-09-27 23:59:59", False, False, False),
        ("2026-09-27T18:30:00Z", "UTC", "2026-09-28 00:00:00", True, True, True),
        ("2026-09-27T22:29:59Z", "UTC", "2026-09-28 03:59:59", True, True, True),
        ("2026-09-27T22:30:00Z", "UTC", "2026-09-28 04:00:00", True, True, False),
        ("2026-09-27 23:59:59", "IST", "2026-09-27 23:59:59", False, False, False),
        ("2026-09-28 00:00:00", "IST", "2026-09-28 00:00:00", False, True, True),
        ("2026-09-28 03:59:59", "IST", "2026-09-28 03:59:59", False, True, True),
        ("2026-09-28 04:00:00", "IST", "2026-09-28 04:00:00", False, True, False),
    ],
)
def test_launch_night_and_rollover(raw, family, expected, rollover, post_launch, night):
    formats, local, rolls = dq.parse_times(pd.Series([raw]))
    post, band = dq.classify_window(local)
    assert formats.iat[0] == family
    assert local.iat[0] == pd.Timestamp(expected)
    assert bool(rolls.iat[0]) is rollover
    assert bool(post.iat[0]) is post_launch
    assert bool(band.iat[0]) is night


def test_invalid_and_missing_timestamp_values():
    formats, local, rolls = dq.parse_times(pd.Series([
        "2026-02-30T05:00:00Z", "2026-09-28T00:00:00+05:30", "",
    ]))
    assert formats.tolist() == ["UTC", "unrecognized", "blank"]
    assert local.isna().all()
    assert not rolls.any()


def test_refund_suffix_is_exact_and_currency_uses_cents():
    suffixes = dq.refund_parent_keys(pd.Series(["O9000001-R", "O9000001", "O9000001-R-R", "T9000001-R"]))
    assert suffixes.iat[0] == "O9000001"
    assert suffixes.iloc[1:].isna().all()
    cents = dq.amount_cents(pd.Series(["-0.29", "10.05", "0", "", "Infinity", "0.001"]))
    assert cents.iloc[:3].tolist() == [-29, 1005, 0]
    assert cents.iloc[3:].isna().all()


def test_duplicate_representations_and_material_conflicts():
    raw = pd.DataFrame([
        ("a", "Mumbai", "2026-09-28 00:00:00", "app", "10"),
        ("a", "Mumbai", "2026-09-28 00:00:00", "app", "10"),
        ("b", "Bombay", "2026-09-27T18:30:00Z", "legacy_pos", "10"),
        ("b", "Mumbai", "2026-09-28 00:00:00", "app", "10"),
        ("c", "Mumbai", "2026-09-28 00:00:00", "app", "10"),
        ("c", "Mumbai", "2026-09-28 00:00:00", "app", "20"),
    ], columns=["order_id", "city", "created_at", "source_system", "gmv"])
    _, local, _ = dq.parse_times(raw.created_at)
    result = dq.duplicate_audit(raw, local, raw.city.replace({"Bombay": "Mumbai"}))
    assert result["exact_surplus_rows"] == 1
    assert result["nonidentical_surplus_rows"] == 2
    assert result["nonidentical_ids"] == 2
    assert result["unresolved_ids_after_normalization"] == 1


def test_store_calendar_retains_empty_nights_and_excludes_end_boundary():
    stores = pd.DataFrame({"store_id": ["open", "closed"], "city": ["Mumbai", "Mumbai"], "night_enabled": ["True", "False"]})
    riders = pd.DataFrame({"rider_id": ["rider"], "city": ["Mumbai"]})
    hourly = pd.DataFrame({"hour": [str(h) for h in range(24)], "rider_cost_per_order": ["58.0"] * 24})
    orders = pd.DataFrame({
        "store_id": ["open", "closed", "open"],
        "local": pd.to_datetime(["2026-09-28 00:00:00", "2026-09-28 00:00:00", "2026-11-23 00:00:00"]),
        "status": ["DELIVERED"] * 3, "is_test": ["False"] * 3,
    })
    post, night = dq.classify_window(orders.local)
    orders = orders.assign(night=night, in_post_launch_study=post & orders.local.lt(dq.END))
    result = dq.audit_store_costs(orders, stores, riders, hourly, {})
    assert result["eligible_store_nights"] == 56
    assert result["zero_order_eligible_store_nights"] == 55
    assert result["raw_delivered_night_rows_at_disabled_stores"] == 1


@pytest.fixture(scope="module")
def report():
    return dq.audit(dq.ROOT)


def test_audit_reproduces_reports_and_original_hashes(report, tmp_path):
    assert report["integrity"]["all_hashes_match_phase_0"]
    assert len(report["integrity"]["original_sha256"]) == 11
    dq.write_reports(report, tmp_path)
    for report_file in tmp_path.iterdir():
        assert report_file.read_bytes() == (dq.ROOT / "reports" / report_file.name).read_bytes()
    assert json.loads((tmp_path / "data_quality_audit.json").read_text(encoding="utf-8")) == report


def test_independent_raw_refund_and_temporal_reconciliation(report):
    """Cross-check pandas joins and UTC diagnostics with stdlib reads of the original CSV."""
    target = dq.ROOT / dq.DATASET / "orders.csv"
    with target.open(encoding="utf-8", newline="") as stream:
        ids = Counter()
        exact_rows = set()
        unique = {}
        raw_refund_rows = utc_count = rollover = 0
        for row in csv.DictReader(stream):
            key = row["order_id"]
            exact_rows.add(tuple(row.values()))
            ids[key] += 1
            unique.setdefault(key, row)
            raw_refund_rows += row["status"] == "REFUNDED"
            if row["created_at"].endswith("Z"):
                utc_count += 1
                utc = datetime.fromisoformat(row["created_at"])
                rollover += utc.date() != utc.astimezone(timezone(timedelta(hours=5, minutes=30))).date()
    assert report["raw_orders"]["duplicates"]["exact_surplus_rows"] == sum(ids.values()) - len(exact_rows)
    assert report["raw_orders"]["duplicates"]["repeated_keys"] == sum(value > 1 for value in ids.values())
    assert report["timestamps"]["raw_formats"]["UTC"] == utc_count
    assert report["timestamps"]["utc_ist_date_rollovers"] == rollover
    match_count, raw_join_count = 0, 0
    matrix = Counter()
    launch = datetime(2026, 9, 28, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    def instant(row):
        parsed = datetime.fromisoformat(row["created_at"])
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=launch.tzinfo)

    for key, row in unique.items():
        if row["status"] != "REFUNDED":
            continue
        assert key.endswith("-R")
        base = key[:-2]
        assert unique[base]["status"] == "DELIVERED"
        parent = unique[base]
        assert all(parent[field] == row[field] for field in ("customer_id", "store_id", "rider_id", "is_test"))
        assert instant(row) - instant(parent) == timedelta(hours=6)
        assert Decimal(0) < -Decimal(row["gmv"]) <= Decimal(parent["gmv"])
        matrix[instant(parent) >= launch, instant(row) >= launch] += 1
        raw_join_count += ids[key] * ids[base]
        match_count += 1
    refund = report["refunds"]
    assert raw_refund_rows == refund["raw_rows"]
    assert match_count == refund["matched_distinct_ids"] == refund["distinct_ids"]
    assert raw_join_count == refund["join_fanout"]["unchecked_raw_inner_join_rows"]
    labels = {False: "before", True: "on_or_after"}
    for parent in labels:
        for event in labels:
            assert matrix[parent, event] == refund["launch_matrix_parent_by_refund_distinct_ids"][labels[parent]][labels[event]]


def test_assignment_store_and_cost_invariants(report):
    experiment = report["experiment"]
    assert experiment["rows"] == experiment["distinct_keys"] == 42_000
    assert experiment["arm_counts"] == {"free_delivery": 21_098, "control": 20_902}
    assert experiment["customers_without_assignment"] == experiment["assignments_without_customer"] == 0
    assert experiment["raw_order_assignment_left_join_rows"] == report["raw_orders"]["rows"]
    assert experiment["by_arm"]["control"]["raw_zero_fee_night_delivered_rows"] == 0
    assert experiment["by_arm"]["free_delivery"]["raw_positive_fee_night_delivered_rows"] == 0
    for reference in report["raw_orders"]["references"].values():
        assert reference["left_join_rows"] == report["raw_orders"]["rows"]
    store = report["store_costs"]
    assert store["store_key"]["distinct_keys"] == 28
    assert store["night_enabled_stores"] == 16
    assert store["eligible_nights"] == 56
    assert store["eligible_store_nights"] == store["active_eligible_store_nights"] + store["zero_order_eligible_store_nights"] == 896
    assert not store["missing_hours"]
    for hour in range(24):
        expected = 58 if hour < 4 else 42 if hour < 6 or hour >= 22 else 34
        assert Decimal(store["rider_cost_amounts_by_hour"][str(hour)]) == expected
    assert store["cost_sheet"]["packaging_cost_per_order"] == 7
    assert store["cost_sheet"]["night_store_cost_per_store_per_night_inr"] == 2300
