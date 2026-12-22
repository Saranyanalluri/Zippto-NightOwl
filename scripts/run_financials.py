"""Build the P3 financial artifacts from the existing P2 datasets."""

import csv
import hashlib
import json
import sqlite3
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from operator import index
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import pandas as pd

if __package__:
    from . import audit_data_quality as audit
    from . import financial_engine as engine
    from .financial_reference import reference_from_sqlite
else:
    import audit_data_quality as audit
    import financial_engine as engine
    from financial_reference import reference_from_sqlite


AFTER_FIXED = tuple(f"{name}_contribution_after_fixed_q4" for name in engine.SCENARIOS)
SUM_FIELDS = (*engine.FINANCIAL_FIELDS, "fixed_cost_paise", *AFTER_FIXED)
P2_TABLES = ("delivered_orders", "refund_events", "hourly_rider_costs", "eligible_store_nights")


def file_hashes(paths):
    result = {}
    for path in paths:
        with path.open("rb") as stream:
            result[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def monetary_text(amount_q4, denominator=1):
    if not denominator:
        return ""
    return str((Decimal(index(amount_q4)).scaleb(-4) / index(denominator)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def verify_rollups(orders, ledger):
    overall = engine.aggregate(orders, ledger)
    city = engine.aggregate(orders, ledger, ["city"])
    store = engine.aggregate(orders, ledger, ["city", "store_id"])
    date = engine.aggregate(orders, ledger, ["ist_date"])
    week = engine.aggregate(orders, ledger, ["week_start_ist"])
    band = engine.aggregate(orders, ledger, ["is_night"], start=engine.LAUNCH)
    hour = engine.aggregate(orders, ledger, ["ist_hour"])
    for rollup in (city, store, date, week, hour):
        engine.check(engine.totals(rollup, SUM_FIELDS) == engine.totals(overall, SUM_FIELDS), "Financial rollup total differs")
    pd.testing.assert_frame_equal(
        store.groupby("city")[list(SUM_FIELDS)].sum().sort_index(),
        city.set_index("city")[list(SUM_FIELDS)].sort_index(), check_dtype=False,
    )
    dates_by_week = date.assign(week_start_ist=engine.week_start(date.ist_date))
    pd.testing.assert_frame_equal(
        dates_by_week.groupby("week_start_ist")[list(SUM_FIELDS)].sum().sort_index(),
        week.set_index("week_start_ist")[list(SUM_FIELDS)].sort_index(), check_dtype=False, check_index_type=False,
    )
    engine.check(band.loc[~band.is_night, "fixed_cost_paise"].eq(0).all()
                 and engine.totals(hour.loc[hour.ist_hour.notna()], ["fixed_cost_paise"])["fixed_cost_paise"] == 0
                 and int(hour.loc[hour.ist_hour.isna(), "fixed_cost_paise"].sum()) == int(ledger.fixed_cost_paise.sum()),
                 "Fixed night cost leaked into day or observed hour groups")
    return overall.iloc[0].to_dict(), {bool(row["is_night"]): row for row in band.to_dict("records")}


def verify_reference(sqlite, source, orders, ledger, overall, bands):
    reference, reference_bands, reference_nights = reference_from_sqlite(sqlite, source)

    def compare(actual, expected, label):
        for key in (*engine.FINANCIAL_FIELDS, "fixed_cost_paise"):
            engine.check(actual[key] == expected[key], f"Independent {label} differs for {key}")
        for scenario in engine.SCENARIOS:
            after = expected[f"{scenario}_contribution_before_fixed_q4"] - 100 * expected["fixed_cost_paise"]
            engine.check(actual[f"{scenario}_contribution_after_fixed_q4"] == after, f"Independent {label} contribution differs")

    compare(overall, reference, "overall")
    for band, values in bands.items():
        compare(values, reference_bands[band], "launch band")
    engine.check(len(ledger) == len(reference_nights), "Reference calendar count differs")
    for row in ledger.to_dict("records"):
        compare(row, reference_nights[row["store_id"], row["city"], row["ist_date"]], "store-night")
    return {"order_rows_read": len(orders), "store_nights_compared": len(ledger),
            "launch_bands_compared": len(bands), "scenarios_compared": len(engine.SCENARIOS), "all_checks_passed": True}


def refund_timing(events):
    parent_after = events.parent_ist_timestamp.ge(engine.LAUNCH + " 00:00:00")
    event_after = events.ist_timestamp.ge(engine.LAUNCH + " 00:00:00")
    after_end = events.ist_timestamp.ge(engine.END + " 00:00:00")
    timing = {}
    for name, mask in (
        ("parent_post_launch_all_supplied", parent_after),
        ("parent_post_launch_events_before_end", parent_after & ~after_end),
        ("prelaunch_parent_with_post_launch_event", ~parent_after & event_after),
        ("event_post_launch_before_end_any_parent", event_after & ~after_end),
        ("event_on_or_after_end_any_parent", after_end),
    ):
        timing[name] = {"events": int(mask.sum()), "refunded_gmv_paise": int(events.loc[mask, "refund_amount_paise"].sum())}
    return timing


def sensitivity(bands):
    rows = []
    for name in engine.SCENARIOS:
        for label in ("night", "day", "all"):
            parts = list(bands.values()) if label == "all" else [bands[label == "night"]]
            count = sum(part["order_count"] for part in parts)
            contribution = sum(part[f"{name}_contribution_after_fixed_q4"] for part in parts)
            primary = sum(part["primary_contribution_after_fixed_q4"] for part in parts)
            adjustment = sum(part[f"{name}_refund_adjustment_q4"] for part in parts)
            rows.append({
                "scenario": name, "band": label, "orders": count,
                "fixed_cost_paise": sum(part["fixed_cost_paise"] for part in parts),
                "refund_revenue_adjustment_q4": adjustment,
                "contribution_after_fixed_q4": contribution, "delta_vs_primary_q4": contribution - primary,
                "contribution_inr": monetary_text(contribution), "delta_vs_primary_inr": monetary_text(contribution - primary),
                "contribution_per_order_inr": monetary_text(contribution, count),
                "delta_per_order_inr": monetary_text(contribution - primary, count),
            })
    return rows


def write_datasets(directory, orders, ledger):
    tables = {"order_financials": orders, "store_night_financial_ledger": ledger}
    with closing(sqlite3.connect(directory / "financial.sqlite")) as sql:
        for name, frame in tables.items():
            frame.to_parquet(directory / f"{name}.parquet", engine="pyarrow", compression="zstd", index=False)
            frame.to_sql(name, sql, index=False, chunksize=10_000)
            engine.check(sql.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] == len(frame), "SQLite output grain differs")
        sql.executescript("""
            CREATE UNIQUE INDEX order_financials_key ON order_financials (order_id);
            CREATE UNIQUE INDEX store_night_financial_key ON store_night_financial_ledger (store_id, ist_date);
            CREATE INDEX order_financials_date ON order_financials (ist_date);
        """)
        measures = ", ".join(engine.FINANCIAL_FIELDS)
        empty_measures = ", ".join(f"0 AS {name}" for name in engine.FINANCIAL_FIELDS)
        sql.executescript(f"""
            CREATE VIEW financial_facts AS
            SELECT 'order' AS fact_type, order_id, customer_id, store_id, city, ist_date, week_start_ist, is_night,
                   ist_hour, {measures}, 0 AS fixed_cost_paise
            FROM order_financials
            UNION ALL
            SELECT 'store_night_fixed' AS fact_type, NULL, NULL, store_id, city, ist_date, week_start_ist, is_night,
                   NULL, {empty_measures}, fixed_cost_paise
            FROM store_night_financial_ledger;
        """)
        recorded = sql.execute("SELECT SUM(order_count), SUM(fixed_cost_paise) FROM financial_facts").fetchone()
        engine.check(recorded == (len(orders), int(ledger.fixed_cost_paise.sum())), "SQL facts multiplied order count or fixed cost")
        engine.check(sql.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "SQLite financial output integrity failed")
        sql.commit()


def markdown(report, rows):
    all_period = report["all_placements"]
    lines = [
        "# P3 financial reconciliation", "",
        "Regenerate with `python scripts/run_financials.py`. The [methodology](../docs/FINANCIAL_METHODOLOGY.md) "
        "records the official source references and treatment choices.", "",
        "## Exact checks", "",
        f"- {report['datasets']['order_financials']['rows']:,} unique delivered orders were preserved.",
        f"- {report['datasets']['store_night_financial_ledger']['rows']:,} store-nights were charged, including "
        f"{report['zero_order_store_nights']:,} empty nights in this extract. Fixed costs total "
        f"₹{Decimal(all_period['fixed_cost_paise']).scaleb(-2):,.2f}.",
        "- City, store, date, week, hour and day/night totals reconciled. Hour-level overhead remains unallocated.",
        "- Independent SQLite-input Decimal calculations agreed for the overall totals, both launch bands and each store-night across all scenarios.",
        f"- All {len(report['original_sha256'])} original hashes and the five P2 source artifact hashes were unchanged.", "",
        "| All 16 weeks | Exact total (paise) |", "| --- | ---: |",
    ]
    for name in ("gmv_paise", "refunded_gmv_paise", "net_gmv_paise", "discount_paise", "delivery_fee_paise",
                 "rider_cost_paise", "packaging_cost_paise", "variable_cost_paise", "fixed_cost_paise"):
        lines.append(f"| {name} | {all_period[name]:,} |")
    lines += ["", "## Since-launch contribution validation", "",
              "| Scenario | Band | Contribution (INR) | INR per order | Delta vs primary (INR) |",
              "| --- | --- | ---: | ---: | ---: |"]
    for row in rows:
        lines.append(f"| {row['scenario']} | {row['band']} | {row['contribution_inr']} | "
                     f"{row['contribution_per_order_inr']} | {row['delta_vs_primary_inr']} |")
    lines += [
        "", "## Refund timing", "",
        "The primary placement cohort includes all supplied refunds linked to its parent orders. "
        "Event timing and the bounded alternative are reported separately.", "",
        "| Timing scope | Refund events | Refunded GMV (paise) |", "| --- | ---: | ---: |",
    ]
    for name, entry in report["refund_timing"].items():
        lines.append(f"| {name} | {entry['events']:,} | {entry['refunded_gmv_paise']:,} |")
    return "\n".join(lines) + "\n"


def run(root=audit.ROOT):
    root = Path(root).resolve()
    source = root / audit.DATASET
    processed = root / "processed"
    sqlite = processed / "night_owl.sqlite"
    p2_files = [sqlite, *(processed / f"{name}.parquet" for name in P2_TABLES)]
    p2_hashes = file_hashes(p2_files)
    original = audit.verify_inputs(root)
    costs = engine.load_costs(source)
    raw = {name: pd.read_parquet(processed / f"{name}.parquet") for name in P2_TABLES}
    hours = raw["hourly_rider_costs"].set_index("hour").rider_cost_per_order_paise
    engine.check(hours.index.is_unique and hours.to_dict() == costs.rider_paise_by_hour, "P2 rider schedule differs from official CSV")
    events = raw["refund_events"]
    orders = engine.order_economics(raw["delivered_orders"], events, costs)
    ledger = engine.store_night_ledger(orders, raw["eligible_store_nights"], costs)
    overall, bands = verify_rollups(orders, ledger)
    p2 = json.loads((root / "reports/cleaning_reconciliation.json").read_text(encoding="utf-8"))
    keys = ("gmv_paise", "discount_paise", "delivery_fee_paise")
    engine.check(len(orders) == p2["tables"]["delivered_orders"]["rows"]
                 and engine.totals(orders, keys) == p2["financial_paise"]["delivered_before_refund_join"]
                 and overall["refunded_gmv_paise"] == p2["financial_paise"]["refund_event_magnitude"],
                 "Order financial base does not reconcile to P2")
    engine.check(len(ledger) == p2["tables"]["eligible_store_nights"]["rows"] == 896
                 and overall["fixed_cost_paise"] == len(ledger) * costs.fixed_night_paise == 206_080_000,
                 "Fixed calendar costs do not reconcile to the expected extract")
    engine.check(overall["packaging_cost_paise"] == len(orders) * costs.packaging_paise
                 and overall["rider_cost_paise"] == sum(int(count) * costs.rider_paise_by_hour[hour]
                                                        for hour, count in orders.ist_hour.value_counts().items()),
                 "Variable cost totals do not reconcile to official rates")
    for scenario in engine.SCENARIOS:
        check_rows = ledger[f"{scenario}_contribution_before_fixed_q4"] - ledger.fixed_cost_paise * engine.Q4_PER_PAISE
        engine.check(check_rows.eq(ledger[f"{scenario}_contribution_after_fixed_q4"]).all(),
                     "Store-night contribution does not reconcile")
    reference = verify_reference(sqlite, source, orders, ledger, overall, bands)
    timing = refund_timing(events)
    engine.check(timing["prelaunch_parent_with_post_launch_event"]["events"] == p2["refunds"]["cross_launch_events"],
                 "Cross-launch refund timing differs from P2")
    report = {
        "all_placements": overall, "post_launch": {"night" if key else "day": value for key, value in bands.items()},
        "datasets": {"order_financials": {"rows": len(orders), "columns": len(orders.columns)},
                     "store_night_financial_ledger": {"rows": len(ledger), "columns": len(ledger.columns)}},
        "original_sha256": original, "p2_input_sha256": p2_hashes, "independent_reference": reference,
        "refund_timing": timing, "zero_order_store_nights": int(ledger.order_count.eq(0).sum()),
        "checks": {name: True for name in (
            "p2_gmv_refunds_discounts_fees", "rider_schedule", "packaging_count", "fixed_calendar_total", "unique_orders",
            "city_store_date_week_hour_rollups", "day_without_night_fixed", "exact_contributions", "inactive_store_nights_retained",
        )},
    }
    rows = sensitivity(bands)
    with TemporaryDirectory(prefix=".p3-stage-", dir=root) as temp:
        stage = Path(temp)
        write_datasets(stage, orders, ledger)
        (stage / "financial_reconciliation.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (stage / "FINANCIAL_RECONCILIATION.md").write_text(markdown(report, rows), encoding="utf-8")
        with (stage / "refund_sensitivity.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        engine.check(audit.verify_inputs(root) == original and file_hashes(p2_files) == p2_hashes, "Input files changed during P3")
        for path in sorted(stage.iterdir()):
            destination = processed if path.suffix in (".parquet", ".sqlite") else root / "reports"
            path.replace(destination / path.name)
    return report


if __name__ == "__main__":
    started = perf_counter()
    result = run()
    print(f"Validated {result['datasets']['order_financials']['rows']:,} orders and "
          f"{result['datasets']['store_night_financial_ledger']['rows']:,} store-nights in {perf_counter() - started:.2f}s.")
