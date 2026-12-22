import csv
import json
import sqlite3
from contextlib import closing
from decimal import Decimal

import pandas as pd
import pytest

from scripts import audit_data_quality as audit
from scripts import financial_engine as engine
from scripts.financial_reference import reference_order
from scripts.run_financials import monetary_text, refund_timing, verify_rollups


@pytest.fixture
def costs():
    return engine.load_costs(audit.ROOT / audit.DATASET)


def order(key="A", stamp="2026-09-28 00:00:00", *, store="S1", city="Mumbai", gmv=10001,
          discount=0, fee=0, refunded=0, n_refunds=0):
    hour = int(stamp[11:13])
    return {
        "order_id": key, "store_id": store, "city": city, "customer_id": "C" + key,
        "ist_timestamp": stamp, "ist_date": stamp[:10], "ist_hour": hour,
        "is_night": hour < 4, "is_post_launch": stamp[:10] >= engine.LAUNCH,
        "gmv_paise": gmv, "discount_paise": discount, "delivery_fee_paise": fee,
        "refund_total_paise": refunded, "refund_event_count": n_refunds,
    }


def refund(key, parent, magnitude, stamp="2026-09-28 06:00:00", placed="2026-09-28 00:00:00"):
    return dict(refund_event_id=key, parent_order_id=parent, refund_amount_paise=magnitude,
                ist_timestamp=stamp, parent_ist_timestamp=placed)


def event_frame(*events):
    return pd.DataFrame(events, columns=[
        "refund_event_id", "parent_order_id", "refund_amount_paise", "ist_timestamp", "parent_ist_timestamp",
    ]).astype({"refund_amount_paise": "int64"})


@pytest.mark.parametrize(("discount", "fee", "refund_amount"), [(0, 0, 0), (1203, 1500, 0), (1203, 0, 3571), (0, 2500, 10001)])
def test_discount_fee_and_full_partial_refunds_match_decimal_reference(costs, discount, fee, refund_amount):
    events = event_frame(refund("R1", "A", refund_amount)) if refund_amount else event_frame()
    raw = pd.DataFrame([order(discount=discount, fee=fee, refunded=refund_amount, n_refunds=len(events))])
    actual = engine.order_economics(raw, events, costs).iloc[0]
    expected = reference_order(
        Decimal("100.01"), Decimal(discount).scaleb(-2), Decimal(fee).scaleb(-2),
        Decimal(refund_amount).scaleb(-2), Decimal(refund_amount).scaleb(-2),
        Decimal(".22"), Decimal(58), Decimal(7),
    )
    assert {key: actual[key] for key in expected} == expected
    assert actual.net_gmv_paise == 10001 - refund_amount
    assert actual.goods_margin_refund_refund_adjustment_q4 == -refund_amount * 22
    assert actual.platform_funded_refund_refund_adjustment_q4 == -refund_amount * 100
    if refund_amount == 10001:
        assert actual.goods_margin_refund_net_revenue_q4 == fee * 100


@pytest.mark.parametrize(("raw_utc", "local_hour", "night", "rate"), [
    ("2026-09-27T18:30:00Z", 0, True, 5800),
    ("2026-09-27T22:29:59Z", 3, True, 5800),
    ("2026-09-27T22:30:00Z", 4, False, 4200),
])
def test_utc_derived_rider_lookup_and_midnight_0400(costs, raw_utc, local_hour, night, rate):
    _, local, _ = audit.parse_times(pd.Series([raw_utc]))
    frame = pd.DataFrame([order(stamp=str(local.iat[0]))])
    result = engine.order_economics(frame, event_frame(), costs).iloc[0]
    assert result.ist_hour == local_hour
    assert bool(result.is_night) is night
    assert result.rider_cost_paise == rate


def test_multiple_refunds_cutoff_exact_boundary_and_cross_launch(costs):
    pre = "2026-09-27 23:59:59"
    late = "2026-11-22 23:59:59"
    frame = pd.DataFrame([order("A", pre, refunded=100, n_refunds=1), order("B", late, refunded=300, n_refunds=2)])
    events = event_frame(
        refund("R1", "A", 100, "2026-09-28 00:00:00", pre),
        refund("R2", "B", 100, "2026-11-22 23:59:59", late),
        refund("R3", "B", 200, "2026-11-23 00:00:00", late),
    )
    result = engine.order_economics(frame, events, costs)
    assert result.refunded_gmv_paise.tolist() == [100, 300]
    assert result.refunded_gmv_as_of_end_paise.tolist() == [100, 100]
    assert result.goods_margin_refund_as_of_end_refund_adjustment_q4.tolist() == [-2200, -2200]
    assert not result.is_post_launch.iloc[0]
    timing = refund_timing(events)
    assert timing["prelaunch_parent_with_post_launch_event"] == {"events": 1, "refunded_gmv_paise": 100}
    assert timing["event_post_launch_before_end_any_parent"]["events"] == 2
    assert timing["event_on_or_after_end_any_parent"]["events"] == 1


def sample_ledger(costs):
    orders = engine.order_economics(pd.DataFrame([
        order("A", gmv=1), order("B", gmv=1),
        order("C", "2026-09-28 04:00:00", store="S2", city="Bengaluru", gmv=1),
    ]), event_frame(), costs)
    calendar = pd.DataFrame([
        ("S1", "Mumbai", "2026-09-28"), ("S1", "Mumbai", "2026-09-29"), ("S2", "Bengaluru", "2026-09-28"),
    ], columns=["store_id", "city", "ist_date"])
    return orders, calendar


def test_empty_nights_multiple_cities_negative_margin_and_no_cost_duplication(costs):
    orders, calendar = sample_ledger(costs)
    ledger = engine.store_night_ledger(orders, calendar, costs)
    assert ledger.order_count.tolist() == [2, 0, 0]
    assert ledger.fixed_cost_paise.tolist() == [230000] * 3
    assert ledger.loc[ledger.order_count.eq(0), "primary_contribution_after_fixed_q4"].tolist() == [-23_000_000] * 2
    overall, bands = verify_rollups(orders, ledger)
    assert overall["order_count"] == 3 and overall["fixed_cost_paise"] == 690000
    assert bands[False]["fixed_cost_paise"] == 0
    assert bands[True]["primary_contribution_after_fixed_q4"] < 0
    by_customer = engine.aggregate(orders, ledger, ["customer_id"])
    assert by_customer.loc[by_customer.customer_id.isna(), "fixed_cost_paise"].tolist() == [690000]
    assert by_customer.loc[by_customer.customer_id.notna(), "fixed_cost_paise"].sum() == 0
    assert monetary_text(-23_000_000, 0) == ""


def test_rounding_delayed_until_aggregate_display(costs):
    orders, calendar = sample_ledger(costs)
    ledger = engine.store_night_ledger(orders, calendar, costs)
    assert orders.merchandise_revenue_q4.tolist() == [22] * 3
    assert monetary_text(22) == "0.00"
    assert monetary_text(engine.aggregate(orders, ledger).merchandise_revenue_q4.iat[0]) == "0.01"
    assert monetary_text(-50) == "-0.01"


def test_reject_duplicate_calendar_and_order_and_refund_keys(costs):
    orders, calendar = sample_ledger(costs)
    with pytest.raises(ValueError, match="calendar key"):
        engine.store_night_ledger(orders, pd.concat([calendar, calendar]), costs)
    with pytest.raises(ValueError, match="input key"):
        engine.order_economics(pd.concat([orders, orders]), event_frame(), costs)
    events = event_frame(refund("R1", "A", 1), refund("R1", "A", 1))
    with pytest.raises(ValueError, match="input key"):
        engine.order_economics(pd.DataFrame([order(gmv=100, refunded=2, n_refunds=2)]), events, costs)


def test_published_financial_storage_and_reconciliation():
    directory = audit.ROOT / "processed"
    metadata = json.loads((audit.ROOT / "reports/financial_reconciliation.json").read_text(encoding="utf-8"))
    assert metadata["original_sha256"] == audit.verify_inputs(audit.ROOT)
    assert all(metadata["checks"].values()) and metadata["independent_reference"]["all_checks_passed"]
    assert metadata["all_placements"]["fixed_cost_paise"] == 206080000
    with closing(sqlite3.connect((directory / "financial.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        for name, key in (("order_financials", "order_id"), ("store_night_financial_ledger", "store_id, ist_date")):
            parquet = pd.read_parquet(directory / f"{name}.parquet")
            sqlite_frame = pd.read_sql_query(f"SELECT * FROM {name} ORDER BY {key}", db, dtype_backend="numpy_nullable")
            key_columns = key.split(", ")
            parquet = parquet.sort_values(key_columns, ignore_index=True)
            assert parquet.shape == sqlite_frame.shape
            pd.testing.assert_frame_equal(parquet.isna(), sqlite_frame.isna())
            for column in parquet:
                left = parquet[column].dropna()
                if pd.api.types.is_bool_dtype(left.dtype):
                    left = left.astype("Int64")
                pd.testing.assert_series_equal(left, sqlite_frame[column].dropna(), check_dtype=False)
        assert db.execute("SELECT SUM(order_count), SUM(fixed_cost_paise) FROM financial_facts").fetchone() == (316981, 206080000)
        assert db.execute("SELECT SUM(fixed_cost_paise) FROM financial_facts WHERE is_night = 0").fetchone() == (0,)
    with (audit.ROOT / "reports/refund_sensitivity.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {(row["scenario"], row["band"]) for row in rows} == {
        (scenario, band) for scenario in engine.SCENARIOS for band in ("night", "day", "all")
    }
