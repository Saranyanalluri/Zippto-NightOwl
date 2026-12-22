"""Order economics and a separate store-night cost ledger."""

import csv
import json
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd


LAUNCH = "2026-09-28"
END = "2026-11-23"
ANALYSIS_START = "2026-08-03"
Q4_PER_PAISE = 100
SCENARIOS = ("primary", "goods_margin_refund", "platform_funded_refund", "goods_margin_refund_as_of_end")
BASE_FIELDS = (
    "order_count", "gmv_paise", "discount_paise", "refunded_gmv_paise", "net_gmv_paise",
    "delivery_fee_paise", "merchandise_revenue_q4", "rider_cost_paise", "packaging_cost_paise",
    "variable_cost_paise",
)
FINANCIAL_FIELDS = BASE_FIELDS + tuple(
    f"{scenario}_{measure}_q4" for scenario in SCENARIOS
    for measure in ("refund_adjustment", "net_revenue", "contribution_before_fixed")
)
LEDGER_KEYS = ["store_id", "city", "ist_date", "week_start_ist", "is_night"]


@dataclass(frozen=True)
class Costs:
    goods_percent: int
    packaging_paise: int
    fixed_night_paise: int
    rider_paise_by_hour: dict[int, int]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def exact_integer(value):
    check(value.is_finite() and value == value.to_integral_value(), "Cost sheet precision exceeds engine units")
    return int(value)


def load_costs(dataset):
    raw = json.loads((dataset / "cost_sheet.json").read_text(encoding="utf-8"), parse_float=Decimal)
    with (dataset / "cost_rider_by_hour.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rider = {int(row["hour"]): exact_integer(Decimal(row["rider_cost_per_order"]) * 100) for row in rows}
    check(len(rows) == len(rider) == 24 and set(rider) == set(range(24)), "Invalid official rider hour coverage")
    costs = Costs(
        exact_integer(Decimal(raw["gross_margin_on_goods"]) * 100),
        exact_integer(Decimal(raw["packaging_cost_per_order"]) * 100),
        exact_integer(Decimal(raw["night_store_cost_per_store_per_night_inr"]) * 100),
        rider,
    )
    check(0 <= costs.goods_percent <= 100
          and min(costs.packaging_paise, costs.fixed_night_paise, *rider.values()) >= 0, "Invalid official cost values")
    return costs


def week_start(dates):
    local = pd.to_datetime(dates, format="%Y-%m-%d", errors="raise")
    return (local - pd.to_timedelta(local.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")


def totals(frame, columns):
    return {name: int(frame[name].sum()) for name in columns}


def order_economics(orders, events, costs):
    check(orders.order_id.is_unique and orders.order_id.notna().all()
          and events.refund_event_id.is_unique and events.refund_event_id.notna().all(), "Duplicate or missing financial input key")
    check(events.parent_order_id.isin(orders.order_id).all(), "Refund lacks a delivered parent")
    check(events.refund_amount_paise.gt(0).all() and events.ist_timestamp.notna().all(), "Invalid refund amount or clock")
    for name in ("gmv_paise", "discount_paise", "delivery_fee_paise", "refund_total_paise", "refund_event_count", "ist_hour"):
        check(pd.api.types.is_integer_dtype(orders[name]) and orders[name].notna().all(), f"Invalid canonical field {name}")
    check(pd.api.types.is_integer_dtype(events.refund_amount_paise), "Refund amount must be integer paise")
    check(orders.gmv_paise.gt(0).all()
          and orders.discount_paise.between(0, orders.gmv_paise).all()
          and orders.delivery_fee_paise.ge(0).all(), "Invalid canonical amounts")
    check(orders.ist_hour.between(0, 23).all()
          and orders.ist_timestamp.str.slice(11, 13).eq(orders.ist_hour.astype(str).str.zfill(2)).all()
          and orders.ist_hour.lt(4).eq(orders.is_night).all()
          and orders.ist_timestamp.str.slice(0, 10).eq(orders.ist_date).all()
          and orders.ist_date.between(ANALYSIS_START, END, inclusive="left").all()
          and orders.ist_date.ge(LAUNCH).eq(orders.is_post_launch).all(), "Canonical IST classification differs")
    refund_amount = events.groupby("parent_order_id").refund_amount_paise
    refunded = orders.order_id.map(refund_amount.sum().astype("Int64")).fillna(0).astype("int64")
    count = orders.order_id.map(refund_amount.size().astype("Int64")).fillna(0).astype("int64")
    check(refunded.eq(orders.refund_total_paise).all() and count.eq(orders.refund_event_count).all()
          and refunded.le(orders.gmv_paise).all(), "Refund event totals differ from P2 or exceed gross GMV")
    as_of = events.loc[events.ist_timestamp.lt(END + " 00:00:00")].groupby("parent_order_id").refund_amount_paise.sum()
    refunded_as_of = orders.order_id.map(as_of.astype("Int64")).fillna(0).astype("int64")
    result = orders.assign(
        week_start_ist=week_start(orders.ist_date), order_count=1,
        refunded_gmv_paise=refunded, refunded_gmv_as_of_end_paise=refunded_as_of,
        net_gmv_paise=orders.gmv_paise - refunded,
        merchandise_revenue_q4=(orders.gmv_paise - orders.discount_paise) * costs.goods_percent,
        rider_cost_paise=orders.ist_hour.map(costs.rider_paise_by_hour).astype("int64"),
        packaging_cost_paise=costs.packaging_paise,
    )
    result["variable_cost_paise"] = result.rider_cost_paise + result.packaging_cost_paise
    base_revenue = result.merchandise_revenue_q4 + result.delivery_fee_paise * Q4_PER_PAISE
    adjustments = (
        0,
        -refunded * costs.goods_percent,
        -refunded * Q4_PER_PAISE,
        -refunded_as_of * costs.goods_percent,
    )
    for scenario, adjustment in zip(SCENARIOS, adjustments):
        result[f"{scenario}_refund_adjustment_q4"] = adjustment
        result[f"{scenario}_net_revenue_q4"] = base_revenue + adjustment
        result[f"{scenario}_contribution_before_fixed_q4"] = base_revenue + adjustment - result.variable_cost_paise * Q4_PER_PAISE
    check(len(result) == len(orders) and result.order_id.is_unique, "Financial enrichment changed order grain")
    return result


def store_night_ledger(orders, calendar, costs):
    check(calendar[["store_id", "ist_date"]].notna().all().all()
          and not calendar.duplicated(["store_id", "ist_date"]).any(), "Store-night calendar key is invalid")
    check(calendar.ist_date.between(LAUNCH, END, inclusive="left").all() and calendar.city.notna().all(),
          "Store-night calendar dates or city are invalid")
    included = orders.loc[orders.is_night & orders.is_post_launch]
    activity = included.groupby(["store_id", "city", "ist_date"], as_index=False)[list(FINANCIAL_FIELDS)].sum()
    activity[list(FINANCIAL_FIELDS)] = activity[list(FINANCIAL_FIELDS)].astype("Int64")
    ledger = calendar.merge(activity, on=["store_id", "city", "ist_date"], how="outer", validate="one_to_one", indicator=True)
    check(not ledger._merge.eq("right_only").any(), "Night activity has no eligible calendar row")
    ledger = ledger.drop(columns="_merge")
    ledger[list(FINANCIAL_FIELDS)] = ledger[list(FINANCIAL_FIELDS)].fillna(0).astype("int64")
    ledger["week_start_ist"] = week_start(ledger.ist_date)
    ledger["is_night"] = True
    ledger["fixed_cost_paise"] = costs.fixed_night_paise
    for scenario in SCENARIOS:
        ledger[f"{scenario}_contribution_after_fixed_q4"] = (
            ledger[f"{scenario}_contribution_before_fixed_q4"] - ledger.fixed_cost_paise * Q4_PER_PAISE
        )
    check(totals(ledger, FINANCIAL_FIELDS) == totals(included, FINANCIAL_FIELDS), "Ledger dropped or duplicated night activity")
    return ledger.sort_values(["store_id", "ist_date"], ignore_index=True)


def aggregate(orders, ledger, dimensions=(), *, start=ANALYSIS_START, end=END):
    """Aggregate by dimensions, carrying unattributable overhead in null buckets."""
    dimensions = list(dimensions)
    check(len(set(dimensions)) == len(dimensions) and set(dimensions) <= set(orders.columns) - set(FINANCIAL_FIELDS),
          "Invalid or repeated aggregation dimension")
    included = orders.loc[orders.ist_date.between(start, end, inclusive="left")]
    overhead = ledger.loc[ledger.ist_date.between(start, end, inclusive="left"), LEDGER_KEYS + ["fixed_cost_paise"]].copy()
    if dimensions:
        activity = included.groupby(dimensions, dropna=False)[list(FINANCIAL_FIELDS)].sum().reset_index()
        for name in set(dimensions) - set(overhead):
            overhead[name] = pd.NA
        fixed = overhead.groupby(dimensions, dropna=False, as_index=False).fixed_cost_paise.sum()
        # Nullable types prevent integer group keys being promoted to floating point.
        for name in dimensions:
            activity[name] = activity[name].convert_dtypes()
            fixed[name] = fixed[name].astype(activity[name].dtype)
        for name, frame in (("fixed_cost_paise", activity), *((field, fixed) for field in FINANCIAL_FIELDS)):
            frame[name] = 0
        result = pd.concat([activity, fixed], ignore_index=True).groupby(dimensions, dropna=False, as_index=False)[
            [*FINANCIAL_FIELDS, "fixed_cost_paise"]
        ].sum()
    else:
        result = pd.DataFrame([{**totals(included, FINANCIAL_FIELDS), "fixed_cost_paise": int(overhead.fixed_cost_paise.sum())}])
    for scenario in SCENARIOS:
        result[f"{scenario}_contribution_after_fixed_q4"] = (
            result[f"{scenario}_contribution_before_fixed_q4"] - result.fixed_cost_paise * Q4_PER_PAISE
        )
    return result
