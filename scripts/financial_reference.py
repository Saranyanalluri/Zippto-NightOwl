"""Independent SQLite-input, row-wise Decimal check of the P3 engine."""

import csv
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal


def read_reference_rates(dataset):
    sheet = json.loads((dataset / "cost_sheet.json").read_text(encoding="utf-8"), parse_float=Decimal)
    with (dataset / "cost_rider_by_hour.csv").open(encoding="utf-8", newline="") as stream:
        rider = {int(row["hour"]): Decimal(row["rider_cost_per_order"]) for row in csv.DictReader(stream)}
    return sheet, rider


def reference_order(gmv, discount, fee, refunded, refunded_as_of, percent, rider, packaging):
    """Compute in Decimal rupees, giving outputs for all interpretations."""
    goods = (gmv - discount) * percent
    costs = rider + packaging
    revenues = {
        "primary": goods + fee,
        "goods_margin_refund": (gmv - discount - refunded) * percent + fee,
        "platform_funded_refund": goods + fee - refunded,
        "goods_margin_refund_as_of_end": (gmv - discount - refunded_as_of) * percent + fee,
    }
    return {
        "gmv_paise": int(gmv.scaleb(2)), "discount_paise": int(discount.scaleb(2)),
        "delivery_fee_paise": int(fee.scaleb(2)), "refunded_gmv_paise": int(refunded.scaleb(2)),
        "net_gmv_paise": int((gmv - refunded).scaleb(2)), "order_count": 1,
        "merchandise_revenue_q4": int(goods.scaleb(4)), "rider_cost_paise": int(rider.scaleb(2)),
        "packaging_cost_paise": int(packaging.scaleb(2)), "variable_cost_paise": int(costs.scaleb(2)),
        **{f"{name}_refund_adjustment_q4": int((value - revenues["primary"]).scaleb(4)) for name, value in revenues.items()},
        **{f"{name}_net_revenue_q4": int(value.scaleb(4)) for name, value in revenues.items()},
        **{f"{name}_contribution_before_fixed_q4": int((value - costs).scaleb(4)) for name, value in revenues.items()},
    }


def reference_from_sqlite(database, dataset):
    sheet, riders = read_reference_rates(dataset)
    ist = timezone(timedelta(hours=5, minutes=30))
    first_night = datetime(2026, 9, 28, tzinfo=ist)
    overall = Counter()
    nights = defaultdict(Counter)
    bands = defaultdict(Counter)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        # The reference groups individual refund events directly in SQL before reading placements.
        query = """
            WITH amounts AS (
                SELECT parent_order_id, SUM(refund_amount_paise) AS total,
                       SUM(CASE WHEN ist_timestamp < '2026-11-23 00:00:00' THEN refund_amount_paise ELSE 0 END) AS as_of
                FROM refund_events GROUP BY parent_order_id
            )
            SELECT o.store_id, o.city, o.raw_timestamp, o.raw_timezone, o.ist_timestamp,
                   o.gmv_paise, o.discount_paise, o.delivery_fee_paise,
                   COALESCE(r.total, 0), COALESCE(r.as_of, 0)
            FROM delivered_orders AS o LEFT JOIN amounts AS r ON o.order_id = r.parent_order_id
        """
        for store, city, raw, zone, expected_ist, *money in connection.execute(query):
            original = datetime.fromisoformat(raw)
            local = original.astimezone(ist) if zone == "UTC" else original.replace(tzinfo=ist)
            if local.strftime("%Y-%m-%d %H:%M:%S") != expected_ist:
                raise ValueError("Reference IST conversion disagrees with P2 timestamp")
            is_night = local.time() < time(4)
            metrics = reference_order(
                *(Decimal(value).scaleb(-2) for value in money), sheet["gross_margin_on_goods"],
                riders[local.hour], sheet["packaging_cost_per_order"],
            )
            overall.update(metrics)
            if local >= first_night:
                bands[is_night].update(metrics)
                if is_night:
                    nights[store, city, local.date().isoformat()].update(metrics)
        fixed = int(sheet["night_store_cost_per_store_per_night_inr"].scaleb(2))
        calendar = set(connection.execute("SELECT store_id, city, ist_date FROM eligible_store_nights"))
        if not nights.keys() <= calendar:
            raise ValueError("Reference activity is outside the independent calendar")
        for key in calendar:
            nights[key]["fixed_cost_paise"] = fixed
        overall["fixed_cost_paise"] = len(calendar) * fixed
        bands[True]["fixed_cost_paise"] = len(calendar) * fixed
    return overall, bands, nights
