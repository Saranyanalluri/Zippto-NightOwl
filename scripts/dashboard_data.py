"""Read-only inputs and grain-aware exploratory filters for the P10 dashboard."""

import csv
import io
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pandas as pd

from . import profitability_model as model
from .run_experiment import LAUNCH, END, digest, read_only
from .verify_answers import ROOT


LAST_DAY = date.fromordinal(END.toordinal() - 1)
ARMS = ("free_delivery", "control")
VALUE_COLUMNS = ("gmv_paise", "net_gmv_paise", "primary_contribution_before_fixed_q4")
FIELDS = ("orders", *VALUE_COLUMNS, "on_time_orders", "known_durations", "fixed_paise", "eligible_store_nights")


@dataclass(frozen=True)
class Filters:
    start: date = LAUNCH
    end: date = LAST_DAY
    city: str | None = None
    store: str | None = None
    band: str = "Night"
    hour: int | None = None
    arm: str | None = None

    @property
    def fixed_supported(self):
        return self.hour is None and self.arm is None


def read_report(name, root=ROOT):
    return json.loads((root / "reports" / name).read_text(encoding="utf-8"))


def paths(root=ROOT):
    return (root / "processed/financial.sqlite", root / "processed/night_owl.sqlite")


def fingerprint(file):
    stat = Path(file).stat()
    return stat.st_size, stat.st_mtime_ns


def load_operations(root=ROOT):
    financial, canonical = paths(root)
    with read_only(financial) as db:
        db.execute("ATTACH DATABASE ? AS canonical", (canonical.resolve().as_uri() + "?mode=ro",))
        orders = pd.read_sql_query("""
            SELECT o.customer_id, o.city, o.store_id, o.ist_date, o.week_start_ist, o.ist_hour, o.is_night,
                   o.gmv_paise, o.net_gmv_paise, o.primary_contribution_before_fixed_q4,
                   o.is_on_time AS on_time_orders, (o.is_on_time IS NOT NULL) AS known_durations,
                   a.experiment_group
            FROM order_financials o LEFT JOIN canonical.experiment_assignments a USING(customer_id)
            WHERE o.is_post_launch = 1
        """, db)
        ledger = pd.read_sql_query("""
            SELECT city, store_id, ist_date, week_start_ist, fixed_cost_paise AS fixed_paise
            FROM store_night_financial_ledger
        """, db)
        stores = pd.read_sql_query("SELECT store_id, city, night_enabled FROM canonical.stores ORDER BY city, store_id", db)
    return orders, ledger, stores


def store_choices(stores, city):
    return stores.loc[stores.city.eq(city), "store_id"].tolist() if city else stores.store_id.tolist()


def hour_choices(band):
    return list(range(4)) if band == "Night" else list(range(4, 24)) if band == "Day" else list(range(24))


def pick_rows(orders, ledger, scope):
    def date_and_location(rows):
        keep = rows.ist_date.between(scope.start.isoformat(), scope.end.isoformat())
        if scope.city:
            keep &= rows.city.eq(scope.city)
        if scope.store:
            keep &= rows.store_id.eq(scope.store)
        return keep

    keep = date_and_location(orders)
    if scope.band != "All dayparts":
        keep &= orders.is_night.eq(scope.band == "Night")
    if scope.hour is not None:
        keep &= orders.ist_hour.eq(scope.hour)
    if scope.arm:
        keep &= orders.experiment_group.eq(scope.arm)
    order_slice = orders.loc[keep]
    # The fixed-cost population comes directly from the calendar. An empty
    # order selection never deletes an otherwise applicable eligible night.
    cost_slice = (ledger.loc[date_and_location(ledger)] if scope.fixed_supported and scope.band != "Day"
                  else ledger.iloc[:0])
    return order_slice, cost_slice


def summaries(orders, ledger, keys, include_fixed=True):
    variable = orders.groupby(keys, sort=True).agg(
        orders=("customer_id", "size"),
        **{metric: (metric, "sum") for metric in (*VALUE_COLUMNS, "on_time_orders", "known_durations")},
    )
    fixed = ledger.groupby(keys, sort=True).agg(fixed_paise=("fixed_paise", "sum"),
                                               eligible_store_nights=("fixed_paise", "size"))
    data = variable.join(fixed, how="outer").reindex(columns=FIELDS).fillna(0).astype("int64").reset_index()
    data["contribution_q4"] = data.primary_contribution_before_fixed_q4 - 100 * data.fixed_paise
    if not include_fixed:
        data["fixed_paise"] = pd.NA
        data["eligible_store_nights"] = pd.NA
    return data


def explore(orders, ledger, scope):
    selected, committed = pick_rows(orders, ledger, scope)
    buyer_counts = selected.customer_id.value_counts()
    amounts = {name: int(selected[name].sum()) for name in (*VALUE_COLUMNS, "on_time_orders", "known_durations")}
    fixed = int(committed.fixed_paise.sum()) if scope.fixed_supported else None
    summary = dict(
        orders=len(selected), buyers=len(buyer_counts), repeat_buyers=int(buyer_counts.ge(2).sum()),
        fixed_paise=fixed, eligible_store_nights=len(committed) if scope.fixed_supported else None,
        contribution_q4=amounts["primary_contribution_before_fixed_q4"] - 100 * (fixed or 0), **amounts,
    )
    return {
        "summary": summary,
        "week": summaries(selected, committed, ["week_start_ist"], scope.fixed_supported),
        "store_week": summaries(selected, committed, ["city", "store_id", "week_start_ist"], scope.fixed_supported),
        "store_night": summaries(selected, committed, ["city", "store_id", "ist_date"], scope.fixed_supported),
        "hour": summaries(selected, committed.iloc[:0].assign(ist_hour=0), ["ist_hour"], False),
    }


def simulator_book(p8):
    row = p8["overall"]
    return model.Economics(
        orders=row["orders"], gross=row["gross_gmv_paise"], refunds=row["refund_paise"], discount=row["discount_paise"],
        fee=row["delivery_fee_paise"], merchandise=row["merchandise_revenue_q4"], rider=row["rider_cost_paise"],
        packaging=row["packaging_cost_paise"], fixed=row["fixed_cost_paise"], nights=row["store_nights"],
        **{treatment: row[f"{treatment}_before_fixed_q4"] for treatment in model.REFUNDS},
    )


def run_scenario(p8, refund, *, volume=0, aov=0, rider=0, fixed=0, fee=0, response="anchor", demand=0):
    book = simulator_book(p8)
    pct = lambda number: D(str(number)) / 100
    rate = D(p8["pricing_anchor"]["central_sensitivity_per_inr"]) * D(str(p8["config"]["price_response_multipliers"][response]))
    plan = model.Scenario(volume_growth=pct(volume), aov_growth=pct(aov), rider_reduction=pct(rider),
                          fixed_reduction=pct(fixed), fee_inr=D(str(fee)), fee_demand_response=rate, demand_shock=pct(demand))
    # The published break-even table uses the validated P8 accounting and
    # fixed-volume assumptions. The interactive outcome uses the same engine.
    thresholds = next(row for row in p8["break_even"] if row["grain"] == "overall" and row["refund_treatment"] == refund)
    rate = D(p8["overall"]["merchandise_revenue_q4"]) / (100 * (book.gross - book.discount))
    return book.after(refund), model.simulate(book, refund, rate, plan), thresholds


def summary_csv(scope, summary):
    output = io.StringIO(newline="")
    row = {**scope.__dict__, "contribution_basis": "after fixed" if scope.fixed_supported else "before fixed", **summary}
    writer = csv.DictWriter(output, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    return output.getvalue().encode("utf-8")


def verified_csv(root=ROOT):
    return (root / "reports/answer_table.csv").read_bytes()


def protected_hashes(root=ROOT):
    files = [*paths(root), root / "processed/questions.sqlite"]
    files.extend(root / "reports" / name for name in (
        "answer_table.json", "answer_table.csv", "ANSWER_TABLE.md", "verification_results.json",
        "financial_reconciliation.json", "experiment_results.json", "retention_results.json", "profitability_results.json",
    ))
    files.extend(sorted((root / "sql").glob("*.sql")))
    return {str(path.relative_to(root)): digest(path) for path in files}
