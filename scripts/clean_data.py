"""Regenerate the P2 local datasets from the verified v1.1 inputs."""

import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import pandas as pd

if __package__:
    from . import audit_data_quality as audit
else:
    import audit_data_quality as audit


MONEY = ["gmv_paise", "discount_paise", "delivery_fee_paise"]
OUTCOMES = ("exact_duplicate", "equivalent_duplicate", "test_excluded", "delivered", "cancelled", "refund")
TABLE_KEYS = {
    "delivered_orders": ("order_id",),
    "refund_events": ("refund_event_id",),
    "cancellations": ("order_id",),
    "customers": ("customer_id",),
    "experiment_assignments": ("customer_id",),
    "stores": ("store_id",),
    "riders": ("rider_id",),
    "hourly_rider_costs": ("hour",),
    "eligible_store_nights": ("store_id", "ist_date"),
    "order_lineage": ("source_record",),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fixed_units(values, scale):
    """Parse fixed-scale decimal text into integer minor units without floats."""
    if scale:
        parts = values.str.extract(rf"^(-?)([0-9]+)(?:\.([0-9]{{1,{scale}}}))?$")
        fraction = parts[2].fillna("").str.pad(scale, side="right", fillchar="0")
    else:
        parts = values.str.extract(r"^(-?)([0-9]+)$")
        fraction = ""
    return (parts[0] + parts[1] + fraction).astype("Int64")


def normalize_city(values):
    city = values.str.strip().str.lower().map(audit.CITIES)
    require(city.notna().all(), "Unrecognized city")
    return city


def normalize_orders(raw):
    columns = ["order_id", "customer_id", "store_id", "rider_id"]
    require(raw[columns].apply(lambda s: s.str.strip().ne("")).all().all(), "Missing required order ID or reference")
    require(raw.status.isin(audit.STATUSES).all(), "Invalid status")
    require(raw.is_test.isin(["True", "False"]).all(), "Invalid test flag")
    require(raw.promo_code.isin(["", "NIGHT15", "SAVE15"]).all(), "Unknown promo code")
    family, local, rollover = audit.parse_times(raw.created_at)
    require(local.notna().all() and raw.source_system.eq(family.map({"UTC": "legacy_pos", "IST": "app"})).all(),
            "Invalid order timestamp or source/timezone combination")
    post_launch, night = audit.classify_window(local)
    duration = fixed_units(raw.delivered_minutes, 1)
    promised = fixed_units(raw.promised_minutes, 0)
    delivered = raw.status.eq("DELIVERED")
    refund = raw.status.eq("REFUNDED")
    test = raw.is_test.eq("True")
    require(promised.notna().all() and promised.gt(0).all(), "Missing or nonpositive promised duration")
    require(raw.loc[~delivered, "delivered_minutes"].eq("").all(), "Unexpected duration on non-delivered event")
    require(duration.loc[delivered].notna().all() and duration.loc[delivered].gt(0).all(),
            "Missing, invalid or nonpositive delivered duration")
    gmv, discount, fee = (fixed_units(raw[c], 2) for c in ("gmv", "discount", "delivery_fee"))
    require(all(s.notna().all() for s in (gmv, discount, fee)), "Missing or invalid financial amount")
    require(gmv[~refund].gt(0).all() and gmv[refund].lt(0).all() and discount.ge(0).all() and fee.ge(0).all(),
            "Unexpected sign on financial amount")
    require(discount[refund].eq(0).all() and fee[refund].eq(0).all(), "Refund has a nonzero discount or fee")
    require(not (discount.gt(gmv) & ~refund & ~test).any(), "Non-test discount exceeds GMV")
    require(local[~refund].ge(audit.START).all() and local[~refund].lt(audit.END).all(), "Placement outside the study window")
    patterns = raw.order_id.str.fullmatch(r"O[0-9]{7}")
    patterns.loc[test] = raw.loc[test, "order_id"].str.fullmatch(r"T[0-9]{7}")
    patterns.loc[refund] = audit.refund_parent_keys(raw.loc[refund, "order_id"]).notna()
    require(patterns.all(), "Unexpected order ID format")
    return raw[columns].assign(
        source_record=raw.index + 2, status=raw.status, is_test=test, city=normalize_city(raw.city),
        raw_city=raw.city, raw_timestamp=raw.created_at, raw_timezone=family, source_system=raw.source_system,
        utc_date_rollover=rollover, ist_timestamp=local.dt.strftime("%Y-%m-%d %H:%M:%S"),
        ist_date=local.dt.strftime("%Y-%m-%d"), ist_hour=local.dt.hour, is_night=night,
        is_post_launch=post_launch, gmv_paise=gmv, discount_paise=discount, delivery_fee_paise=fee,
        promo_code=raw.promo_code.replace("", None), promised_minutes=promised, delivered_tenths_minute=duration,
        is_on_time=duration.le(promised * 10),
    )


def deduplicate(raw, events):
    """Reject material conflicts before selecting the lowest source record per ID."""
    order = events.sort_values("source_record", kind="stable").index
    events = events.loc[order]
    require(events.source_record.is_unique, "Repeated source record number")
    exact = raw.loc[order].duplicated()
    variants = events.loc[~exact & events.order_id.duplicated(keep=False)]
    representation = ["source_record", "raw_city", "raw_timestamp", "raw_timezone", "source_system", "utc_date_rollover"]
    conflicts = variants.drop(columns=representation).drop_duplicates()
    conflicts = conflicts.loc[conflicts.order_id.duplicated(), "order_id"]
    require(conflicts.empty, f"Material duplicate conflict for IDs {conflicts.head(5).tolist()}")
    equivalent = ~exact & events.order_id.duplicated()
    canonical = events.loc[~(exact | equivalent)].copy()
    lineage = events[["source_record", "order_id", "status", "is_test", "raw_timezone", "utc_date_rollover"]].copy()
    lineage["city_normalized"] = events.raw_city.ne(events.city)
    lineage["selected_source_record"] = events.order_id.map(canonical.set_index("order_id").source_record)
    lineage["outcome"] = events.status.map({"DELIVERED": "delivered", "CANCELLED": "cancelled", "REFUNDED": "refund"})
    lineage.loc[events.is_test, "outcome"] = "test_excluded"
    lineage.loc[equivalent, "outcome"] = "equivalent_duplicate"
    lineage.loc[exact, "outcome"] = "exact_duplicate"
    return canonical.loc[~canonical.is_test].copy(), lineage


def money_totals(frame, fields=MONEY):
    return {name: int(frame[name].sum()) for name in fields}


def reconcile_refunds(delivered, refunds):
    """Join events with validated parent keys, then roll up to one row per parent."""
    require(delivered.order_id.is_unique and refunds.refund_event_id.is_unique,
            "Nonunique order or refund ID before join")
    require(refunds.parent_order_id.notna().all(), "Missing validated refund parent key")
    metadata = ["customer_id", "store_id", "rider_id", "city", "is_test"]
    parent_fields = metadata + ["source_record", "ist_timestamp", "is_post_launch", "gmv_paise"]
    parent = delivered.set_index("order_id")[parent_fields].add_prefix("parent_")
    events = refunds.join(parent, on="parent_order_id", how="left", validate="many_to_one")
    require(events.parent_source_record.notna().all(), "Refund has no canonical delivered parent")
    require(all(events[column].eq(events[f"parent_{column}"]).all() for column in metadata),
            "Refund and parent metadata disagree")
    require(events.ist_timestamp.ge(events.parent_ist_timestamp).all(), "Refund precedes its parent")
    events = events.drop(columns=[f"parent_{column}" for column in metadata])
    events["refund_amount_paise"] = -events.gmv_paise
    require(events.refund_amount_paise.gt(0).all(), "Refund magnitude must be positive")
    events["cross_launch_refund"] = ~events.parent_is_post_launch & events.is_post_launch
    totals = events.groupby("parent_order_id").agg(
        refund_event_count=("refund_event_id", "size"), refund_total_paise=("refund_amount_paise", "sum"),
    )
    joined = delivered.join(totals, on="order_id", how="left", validate="one_to_one")
    for column in totals:
        joined[column] = joined[column].fillna(0).astype("int64")
    require(len(joined) == len(delivered) and money_totals(joined) == money_totals(delivered),
            "Refund join changed order grain or original financial values")
    require(joined.refund_total_paise.le(joined.gmv_paise).all(), "Aggregate refund exceeds delivered GMV")
    require(int(joined.refund_event_count.sum()) == len(events)
            and int(joined.refund_total_paise.sum()) == int(events.refund_amount_paise.sum()),
            "Refund rollup failed reconciliation")
    return joined, events


def validate_key(frame, column):
    require(frame[column].notna().all() and frame[column].ne("").all() and frame[column].is_unique,
            f"Invalid or repeated dimension key {column}")


def input_table(dataset, name):
    return pd.read_csv(dataset / f"{name}.csv", dtype=str, keep_default_na=False, encoding="utf-8")


def load_dimensions(dataset):
    dimensions = {}
    for name, key in (("customers", "customer_id"), ("stores", "store_id"), ("riders", "rider_id")):
        table = input_table(dataset, name)
        validate_key(table, key)
        dimensions[name] = table.assign(city=normalize_city(table.city), source_record=table.index + 2)
    customers, stores = dimensions["customers"], dimensions["stores"]
    assignments = input_table(dataset, "experiment_assignment")
    validate_key(assignments, "customer_id")
    require(set(assignments.customer_id) == set(customers.customer_id), "Assignment/customer coverage differs")
    require(assignments.experiment_group.isin(audit.ARMS).all(), "Invalid experiment assignment")
    for table, column in ((customers, "signup_date"), (assignments, "assigned_at")):
        parsed = pd.to_datetime(table[column], format="%Y-%m-%d", errors="coerce")
        require(parsed.notna().all() and parsed.dt.strftime("%Y-%m-%d").eq(table[column]).all(), f"Invalid {column}")
    signup = assignments.customer_id.map(customers.set_index("customer_id").signup_date)
    require(assignments.assigned_at.ge(signup).all(), "Assignment predates customer signup")
    require(stores.night_enabled.isin(["True", "False"]).all(), "Invalid night-enabled store flag")
    stores["night_enabled"] = stores.night_enabled.eq("True")
    hourly = input_table(dataset, "cost_rider_by_hour")
    hours = fixed_units(hourly.hour, 0)
    rate = fixed_units(hourly.rider_cost_per_order, 2)
    require(len(hours) == 24 and set(hours.dropna()) == set(range(24)), "Incomplete or repeated rider-cost hours")
    require(rate.notna().all() and rate.ge(0).all(), "Invalid rider-cost amount")
    dimensions["experiment_assignments"] = assignments.assign(source_record=assignments.index + 2)
    dimensions["hourly_rider_costs"] = pd.DataFrame({
        "hour": hours, "rider_cost_per_order_paise": rate, "source_record": hourly.index + 2,
    })
    return dimensions


def store_night_calendar(stores, start=audit.LAUNCH, end=audit.END):
    dates = pd.DataFrame({"ist_date": pd.date_range(start, end, inclusive="left").strftime("%Y-%m-%d")})
    return stores.loc[stores.night_enabled, ["store_id", "city"]].merge(dates, how="cross")


def build_tables(raw, dimensions):
    events = normalize_orders(raw)
    canonical, lineage = deduplicate(raw, events)
    for table, key in (("customers", "customer_id"), ("stores", "store_id"), ("riders", "rider_id")):
        matched_city = canonical[key].map(dimensions[table].set_index(key).city)
        require(matched_city.notna().all(), f"Unmatched non-test {key}")
        require(canonical.city.eq(matched_city).all(), f"Non-test city differs from {table}")
    delivered_before = canonical.loc[canonical.status.eq("DELIVERED")]
    refunds = canonical.loc[canonical.status.eq("REFUNDED")].rename(columns={"order_id": "refund_event_id"})
    refunds = refunds.assign(parent_order_id=audit.refund_parent_keys(refunds.refund_event_id))
    delivered, refunds = reconcile_refunds(delivered_before, refunds)
    calendar = store_night_calendar(dimensions["stores"])
    observed = delivered.loc[delivered.is_night & delivered.is_post_launch, ["store_id", "ist_date"]].drop_duplicates()
    all_nights = pd.MultiIndex.from_frame(calendar[["store_id", "ist_date"]])
    observed_nights = pd.MultiIndex.from_frame(observed)
    require(observed_nights.isin(all_nights).all(), "Observed post-launch delivered night outside eligible calendar")
    tables = {
        "delivered_orders": delivered,
        "refund_events": refunds,
        "cancellations": canonical.loc[canonical.status.eq("CANCELLED")],
        **dimensions,
        "eligible_store_nights": calendar,
        "order_lineage": lineage,
    }
    report = make_reconciliation(events, tables, delivered_before, int((~all_nights.isin(observed_nights)).sum()))
    return {name: tables[name].sort_values(list(key), kind="stable").reset_index(drop=True)
            for name, key in TABLE_KEYS.items()}, report


def make_reconciliation(events, tables, before, zero_nights):
    lineage, delivered, refunds = (tables[name] for name in ("order_lineage", "delivered_orders", "refund_events"))
    by_outcome = events[MONEY].groupby(lineage.outcome).sum()
    waterfall = [{"stage": "raw_input", "rows": len(events), "remaining_rows": len(events)}]
    money_by_outcome = {}
    remaining = len(events)
    for outcome in OUTCOMES:
        rows = int(lineage.outcome.eq(outcome).sum())
        remaining -= rows
        waterfall.append({"stage": outcome, "rows": rows, "remaining_rows": remaining})
        money_by_outcome[outcome] = {
            column: int(by_outcome.loc[outcome, column]) if outcome in by_outcome.index else 0 for column in MONEY
        }
    require(remaining == 0 and len(lineage) == len(events) and lineage.source_record.is_unique,
            "Raw row waterfall does not reconcile")
    raw_totals = money_totals(events)
    require(all(sum(m[column] for m in money_by_outcome.values()) == total for column, total in raw_totals.items()),
            "Raw financial waterfall does not reconcile")
    for outcome, table_name in (("delivered", "delivered_orders"), ("cancelled", "cancellations"), ("refund", "refund_events")):
        require(money_by_outcome[outcome] == money_totals(tables[table_name]), f"Canonical {outcome} financial totals differ")
    return {
        "waterfall": waterfall, "raw_timezone_rows": audit.tally(lineage.raw_timezone),
        "tables": {name: {"rows": len(frame), "columns": len(frame.columns)} for name, frame in tables.items()},
        "financial_paise": {
            "raw_input": raw_totals, "by_outcome": money_by_outcome,
            "delivered_before_refund_join": money_totals(before),
            "delivered_after_refund_join": money_totals(delivered),
            "refund_event_magnitude": int(refunds.refund_amount_paise.sum()),
            "delivered_refund_totals": int(delivered.refund_total_paise.sum()),
        },
        "refunds": {
            "events_linked": len(refunds), "distinct_parents": int(refunds.parent_order_id.nunique()),
            "cross_launch_events": int(refunds.cross_launch_refund.sum()),
            "parents_with_multiple_events": int(delivered.refund_event_count.gt(1).sum()),
            "delivered_rows_before_join": len(before), "delivered_rows_after_join": len(delivered),
        },
        "zero_order_store_nights": zero_nights,
    }


def check_p1_baseline(report, baseline):
    outcomes = {row["stage"]: row["rows"] for row in report["waterfall"]}
    duplicate_audit = baseline["raw_orders"]["duplicates"]
    comparisons = {
        "Raw order rows": (outcomes["raw_input"], baseline["raw_orders"]["rows"]),
        "Exact duplicates": (outcomes["exact_duplicate"], duplicate_audit["exact_surplus_rows"]),
        "Equivalent duplicates": (outcomes["equivalent_duplicate"], duplicate_audit["nonidentical_surplus_rows"]),
        "Raw timezone counts": (report["raw_timezone_rows"], baseline["timestamps"]["raw_formats"]),
        "Refund events": (report["refunds"]["events_linked"], baseline["refunds"]["distinct_ids"]),
        "Cross-launch refunds": (
            report["refunds"]["cross_launch_events"],
            baseline["refunds"]["launch_matrix_parent_by_refund_distinct_ids"]["before"]["on_or_after"],
        ),
        "Experiment assignments": (report["tables"]["experiment_assignments"]["rows"], baseline["experiment"]["rows"]),
        "Eligible store-nights": (report["tables"]["eligible_store_nights"]["rows"], baseline["store_costs"]["eligible_store_nights"]),
    }
    for name, (actual, expected) in comparisons.items():
        require(actual == expected, f"P1 baseline differs for {name}: {actual} versus {expected}")
    return {name: True for name in comparisons}


def write_datasets(tables, directory, report):
    database = directory / "night_owl.sqlite"
    with closing(sqlite3.connect(database)) as connection:
        for name, frame in tables.items():
            frame.to_parquet(directory / f"{name}.parquet", engine="pyarrow", index=False, compression="zstd")
            frame.to_sql(name, connection, index=False, if_exists="fail", chunksize=10_000)
            columns = ", ".join(TABLE_KEYS[name])
            connection.execute(f"CREATE UNIQUE INDEX unique_{name} ON {name} ({columns})")
            stored = connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            require(stored == len(frame), f"Stored row count differs for {name}")
        connection.execute("CREATE INDEX refunds_by_parent ON refund_events (parent_order_id)")
        connection.execute("CREATE INDEX lineage_by_event ON order_lineage (order_id)")
        connection.commit()
        amounts = connection.execute(
            "SELECT SUM(gmv_paise), SUM(discount_paise), SUM(delivery_fee_paise), SUM(refund_total_paise) FROM delivered_orders"
        ).fetchone()
        refund_total = connection.execute("SELECT SUM(refund_amount_paise) FROM refund_events").fetchone()[0]
        financial = report["financial_paise"]
        expected = tuple(financial["delivered_before_refund_join"][name] for name in MONEY)
        require(amounts[:3] == expected and amounts[3] == refund_total == financial["refund_event_magnitude"],
                "Stored SQLite financial totals differ")
        require(connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "SQLite integrity check failed")


def cleaning_markdown(report):
    rows = [
        "# P2 cleaning report", "",
        "Regenerate the Parquet tables, SQLite database and reconciliation reports from the workspace root.", "",
        "```powershell", "python scripts/clean_data.py", "```", "",
        "## Raw-to-clean waterfall", "",
        "After the raw input row, each stage assigns rows to one exclusive outcome. Remaining rows are still unassigned.", "",
        "| Stage | Rows | Remaining |", "| --- | ---: | ---: |",
    ]
    rows.extend(f"| {r['stage']} | {r['rows']:,} | {r['remaining_rows']:,} |" for r in report["waterfall"])
    rows += ["", "## Output dimensions", "", "| Table | Rows | Columns |", "| --- | ---: | ---: |"]
    rows.extend(f"| {name} | {shape['rows']:,} | {shape['columns']} |" for name, shape in report["tables"].items())
    financial = report["financial_paise"]
    refunds = report["refunds"]
    rows += [
        "", "## Refund and financial reconciliation", "",
        f"- {refunds['events_linked']:,} distinct events linked to {refunds['distinct_parents']:,} delivered orders. "
        f"{refunds['cross_launch_events']:,} have a pre-launch parent and an event on or after launch.",
        f"- The refund join preserved {refunds['delivered_rows_after_join']:,} delivered rows and all three delivered financial totals. "
        f"The refund event sum and delivered refund rollup both equal {financial['refund_event_magnitude']:,} paise.",
        "- Contribution margin refund treatment and any future reporting cutoff remain open. Both event and parent placement timestamps are retained.",
        "", "| Delivered money field | Before refund join (paise) | After refund join (paise) |", "| --- | ---: | ---: |",
    ]
    rows.extend(f"| {name} | {financial['delivered_before_refund_join'][name]:,} | {financial['delivered_after_refund_join'][name]:,} |"
                for name in MONEY)
    rows += [
        "", "## Validation and dependencies", "",
        f"- Verified all {len(report['original_sha256'])} source hashes before and after processing. "
        f"Raw UTC stamps total {report['raw_timezone_rows']['UTC']:,}. Duplicate, timezone, refund, assignment and calendar counts reconcile to P1.",
        f"- The independent calendar retained all eligible nights. There are {report['zero_order_store_nights']:,} with zero observed delivered orders.",
        "- The isolated official PyPI request returned no DuckDB distribution in this environment. "
        "Pandas handles transformations, available PyArrow writes Zstandard-compressed Parquet and Python's standard-library SQLite supports local executable SQL.",
        "- See the [processed data dictionary](../docs/PROCESSED_DATA_DICTIONARY.md) for field types, lineage, keys and canonicalization rules.",
        "",
    ]
    return "\n".join(rows)


def write_reports(report, directory):
    (directory / "cleaning_reconciliation.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (directory / "CLEANING_REPORT.md").write_text(cleaning_markdown(report), encoding="utf-8")
    with (directory / "cleaning_waterfall.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["stage", "rows", "remaining_rows"])
        writer.writeheader()
        writer.writerows(report["waterfall"])


def run(root=audit.ROOT, output_root=None):
    root = Path(root).resolve()
    output_root = root if output_root is None else Path(output_root).resolve()
    source = root / audit.DATASET
    require(output_root != source and source not in output_root.parents, "Output path overlaps source directory")
    hashes = audit.verify_inputs(root)
    baseline = json.loads((root / "reports/data_quality_audit.json").read_text(encoding="utf-8"))
    tables, report = build_tables(input_table(source, "orders"), load_dimensions(source))
    report["p1_checks"] = check_p1_baseline(report, baseline)
    report["original_sha256"] = hashes
    report["storage"] = {"parquet_engine": "pyarrow", "parquet_compression": "zstd", "sql_engine": "SQLite"}
    output_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p2-stage-", dir=output_root) as temp:
        stage = Path(temp)
        processed = stage / "processed"
        reports = stage / "reports"
        processed.mkdir()
        reports.mkdir()
        write_datasets(tables, processed, report)
        write_reports(report, reports)
        require(audit.verify_inputs(root) == hashes, "Original file hashes changed during cleaning")
        for directory in (processed, reports):
            target = output_root / directory.name
            require(target.resolve() != source and source not in target.resolve().parents,
                    "Output directory resolves inside the source directory")
            target.mkdir(exist_ok=True)
            for path in sorted(directory.iterdir()):
                path.replace(target / path.name)
    return report


if __name__ == "__main__":
    start = perf_counter()
    result = run()
    print(f"Wrote {len(result['tables'])} tables in Parquet and SQLite and 3 reports in {perf_counter() - start:.2f}s.")
