import hashlib
import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from scripts import audit_data_quality as audit
from scripts import clean_data as clean


def raw_row(**changes):
    return {
        "order_id": "O9000001", "customer_id": "SYNTH_CUSTOMER", "store_id": "SMUM00", "rider_id": "SYNTH_RIDER",
        "city": "Mumbai", "created_at": "2026-09-28 00:00:00", "source_system": "app", "status": "DELIVERED",
        "gmv": "100.01", "discount": "12.03", "delivery_fee": "15.00", "promo_code": "SAVE15",
        "promised_minutes": "15", "delivered_minutes": "15.0", "is_test": "False", **changes,
    }


def refund_row(**changes):
    return raw_row(**{
        "order_id": "O9000001-R", "status": "REFUNDED", "created_at": "2026-09-28 05:59:59",
        "gmv": "-10.03", "discount": "0", "delivery_fee": "0", "delivered_minutes": "", "promo_code": "", **changes,
    })


def normalized_rows(*rows):
    raw = pd.DataFrame(rows)
    return raw, clean.normalize_orders(raw)


def refund_fixture():
    parent = raw_row(created_at="2026-09-27 23:59:59")
    raw, events = normalized_rows(parent, refund_row(), refund_row())
    canonical, lineage = clean.deduplicate(raw, events)
    delivered = canonical.loc[canonical.status.eq("DELIVERED")].copy()
    refunds = canonical.loc[canonical.status.eq("REFUNDED")].rename(columns={"order_id": "refund_event_id"})
    refunds["parent_order_id"] = audit.refund_parent_keys(refunds.refund_event_id)
    return delivered, refunds, lineage


def test_exact_and_normalized_duplicates_select_lowest_source_record():
    duplicate = raw_row(city="Bombay", created_at="2026-09-27T18:30:00Z", source_system="legacy_pos")
    raw, events = normalized_rows(duplicate, raw_row(), duplicate)
    kept, lineage = clean.deduplicate(raw.iloc[::-1], events.iloc[::-1])
    assert kept.source_record.tolist() == [2]
    assert kept.raw_city.tolist() == ["Bombay"]
    assert kept.city.tolist() == ["Mumbai"]
    assert kept.raw_timezone.tolist() == ["UTC"]
    assert lineage.outcome.tolist() == ["delivered", "equivalent_duplicate", "exact_duplicate"]
    assert lineage.selected_source_record.tolist() == [2, 2, 2]


def test_conflicting_duplicates_rejected():
    raw, events = normalized_rows(raw_row(), raw_row(gmv="101.01"))
    with pytest.raises(ValueError, match="Material duplicate conflict"):
        clean.deduplicate(raw, events)


def test_tests_removed_after_duplicates_and_cancellations_preserved():
    test = raw_row(order_id="T9000002", is_test="True", gmv="1", discount="17.13")
    cancelled = raw_row(order_id="O9000003", status="CANCELLED", delivered_minutes="")
    raw, events = normalized_rows(raw_row(), test, cancelled, test)
    canonical, lineage = clean.deduplicate(raw, events)
    assert canonical.status.tolist() == ["DELIVERED", "CANCELLED"]
    assert lineage.outcome.tolist() == ["delivered", "test_excluded", "cancelled", "exact_duplicate"]


@pytest.mark.parametrize(
    ("source", "raw", "ist", "hour", "night", "launched"),
    [
        ("legacy_pos", "2026-09-27T18:29:59Z", "2026-09-27 23:59:59", 23, False, False),
        ("legacy_pos", "2026-09-27T18:30:00Z", "2026-09-28 00:00:00", 0, True, True),
        ("app", "2026-09-28 03:59:59", "2026-09-28 03:59:59", 3, True, True),
        ("app", "2026-09-28 04:00:00", "2026-09-28 04:00:00", 4, False, True),
    ],
)
def test_timestamp_boundaries(source, raw, ist, hour, night, launched):
    _, events = normalized_rows(raw_row(created_at=raw, source_system=source))
    event = events.iloc[0]
    assert event.raw_timestamp == raw
    assert event.ist_timestamp == ist and event.ist_date == ist[:10] and event.ist_hour == hour
    assert bool(event.is_night) is night and bool(event.is_post_launch) is launched


@pytest.mark.parametrize(
    ("changes", "pattern"),
    [
        ({"customer_id": ""}, "Missing required"),
        ({"created_at": ""}, "Invalid order timestamp"),
        ({"source_system": "legacy_pos"}, "Invalid order timestamp"),
        ({"delivery_fee": ""}, "Missing or invalid financial"),
        ({"delivered_minutes": ""}, "Missing, invalid or nonpositive delivered duration"),
    ],
)
def test_missing_required_fields_are_rejected(changes, pattern):
    with pytest.raises(ValueError, match=pattern):
        normalized_rows(raw_row(**changes))


def test_on_time_includes_equal_to_promise():
    _, events = normalized_rows(raw_row(), raw_row(order_id="O9000002", delivered_minutes="15.1"))
    assert events.is_on_time.tolist() == [True, False]
    assert events.delivered_tenths_minute.tolist() == [150, 151]


def test_refunds_deduplicate_link_and_preserve_cross_launch():
    delivered, refunds, lineage = refund_fixture()
    assert lineage.outcome.tolist() == ["delivered", "refund", "exact_duplicate"]
    result, linked = clean.reconcile_refunds(delivered, refunds)
    assert linked.parent_order_id.tolist() == ["O9000001"]
    assert linked.refund_event_id.tolist() == ["O9000001-R"]
    assert linked.cross_launch_refund.tolist() == [True]
    assert linked.parent_ist_timestamp.tolist() == ["2026-09-27 23:59:59"]
    assert linked.ist_timestamp.tolist() == ["2026-09-28 05:59:59"]
    assert result.refund_total_paise.tolist() == [1003]


def test_multiple_distinct_refunds_aggregate_once_with_verified_parent_keys():
    delivered, refunds, _ = refund_fixture()
    # A second legitimate ID with an explicit parent supplied by a trusted upstream mapping.
    second = refunds.assign(refund_event_id="separate_refund_event", gmv_paise=-1299)
    enriched, linked = clean.reconcile_refunds(delivered, pd.concat([refunds, second]))
    assert len(enriched) == len(delivered) == 1
    assert enriched.refund_event_count.tolist() == [2]
    assert enriched.refund_total_paise.tolist() == [2302]
    assert linked.refund_amount_paise.sum() == 2302
    assert clean.money_totals(enriched) == clean.money_totals(delivered) == dict(zip(clean.MONEY, (10001, 1203, 1500)))


@pytest.mark.parametrize("failure", ["duplicate_parent", "duplicate_refund", "missing_parent", "over_total"])
def test_refund_constraints_reject_fanout_or_bad_amount(failure):
    delivered, refunds, _ = refund_fixture()
    if failure == "duplicate_parent":
        delivered = pd.concat([delivered, delivered])
    elif failure == "duplicate_refund":
        refunds = pd.concat([refunds, refunds])
    elif failure == "missing_parent":
        refunds = refunds.assign(parent_order_id="O9000999")
    else:
        refunds = refunds.assign(gmv_paise=-10002)
    with pytest.raises(ValueError):
        clean.reconcile_refunds(delivered, refunds)


def test_calendar_retains_synthetic_empty_nights():
    stores = pd.DataFrame({
        "store_id": ["enabled", "disabled"], "city": ["Mumbai", "Mumbai"], "night_enabled": [True, False],
    })
    calendar = clean.store_night_calendar(stores, pd.Timestamp("2026-09-28"), pd.Timestamp("2026-09-30"))
    order_counts = pd.DataFrame({"store_id": ["enabled"], "ist_date": ["2026-09-28"], "num_orders": [1]})
    enriched = calendar.merge(order_counts, how="left", validate="one_to_one")
    assert enriched[["store_id", "ist_date"]].values.tolist() == [["enabled", "2026-09-28"], ["enabled", "2026-09-29"]]
    assert enriched.num_orders.fillna(0).tolist() == [1, 0]


def file_hashes(directory):
    result = {}
    for path in directory.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                result[path.relative_to(directory)] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def test_full_run_reconciles_persists_and_is_byte_reproducible(tmp_path):
    initial = clean.run(audit.ROOT, tmp_path)
    hashes = file_hashes(tmp_path)
    repeated = clean.run(audit.ROOT, tmp_path)
    assert file_hashes(tmp_path) == hashes
    assert len(hashes) == 14 and initial == repeated
    assert initial["waterfall"][-1]["remaining_rows"] == 0
    assert sum(row["rows"] for row in initial["waterfall"][1:]) == initial["waterfall"][0]["rows"]
    assert initial["refunds"]["cross_launch_events"] == 33
    assert initial["financial_paise"]["delivered_before_refund_join"] == initial["financial_paise"]["delivered_after_refund_join"]
    assert initial["tables"]["experiment_assignments"]["rows"] == 42_000
    assert initial["tables"]["eligible_store_nights"]["rows"] == 896
    assert initial["original_sha256"] == audit.verify_inputs(audit.ROOT)
    storage = tmp_path / "processed"
    with closing(sqlite3.connect(storage / "night_owl.sqlite")) as conn:
        for name, key in clean.TABLE_KEYS.items():
            parquet_frame = pd.read_parquet(storage / f"{name}.parquet")
            sqlite_frame = pd.read_sql_query(f"SELECT * FROM {name} ORDER BY {', '.join(key)}", conn, dtype_backend="numpy_nullable")
            for column in parquet_frame.select_dtypes(include=["bool", "boolean"]).columns:
                parquet_frame[column] = parquet_frame[column].astype("Int64")
            pd.testing.assert_frame_equal(parquet_frame.isna(), sqlite_frame.isna())
            for column in parquet_frame:
                pd.testing.assert_series_equal(
                    parquet_frame[column].dropna(), sqlite_frame[column].dropna(), check_dtype=False,
                )
