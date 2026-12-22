"""Reconcile the answer queries to independent canonical and prior-phase checks."""

import json
from collections import Counter, defaultdict
from fractions import Fraction


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def validate(connection, results, root):
    reports = root / "reports"
    p1 = json.loads((reports / "data_quality_audit.json").read_text(encoding="utf-8"))
    p2 = json.loads((reports / "cleaning_reconciliation.json").read_text(encoding="utf-8"))
    p3 = json.loads((reports / "financial_reconciliation.json").read_text(encoding="utf-8"))
    by_label = {question: {r["label"]: r for r in rows} for question, rows in results.items()}
    checked = {}

    def check(question, condition, evidence):
        verify(condition, f"Q{question:02d} validation failed: {evidence}")
        checked.setdefault(question, []).append(evidence)

    def pair(question, label):
        row = by_label[question][label]
        return row["numerator"], row["denominator"]

    # Read the original P2 population. Use stored P2 time flags and independently
    # aggregate signed events by parent, without depending on the answer views.
    refunds = Counter()
    for parent, amount in connection.execute("SELECT parent_order_id, refund_amount_paise FROM canonical.refund_events"):
        refunds[parent] += amount
    counts = Counter()
    city_gross, city_refunds, band_gross, band_refunds, timely = (Counter() for _ in range(5))
    customers = Counter()
    for oid, uid, city, is_night, gross, promised, actual in connection.execute("""
        SELECT order_id, customer_id, city, is_night, gmv_paise, promised_minutes, delivered_tenths_minute
        FROM canonical.delivered_orders WHERE is_post_launch = 1
    """):
        band = "night" if is_night else "day"
        counts[band] += 1
        city_gross[city] += gross
        city_refunds[city] += refunds[oid]
        band_gross[band] += gross
        band_refunds[band] += refunds[oid]
        verify(promised is not None and actual is not None, "Q05 validation failed: P2 contains a missing delivered duration")
        timely[band] += actual <= promised * 10
        if is_night:
            customers[uid] += 1

    n = connection.execute("SELECT COUNT(*) FROM canonical.delivered_orders").fetchone()[0]
    check(1, pair(1, "all 16 weeks") == (n, None) and n == p2["tables"]["delivered_orders"]["rows"],
          "Count matches the canonical P2 delivered-order population and reconciliation.")
    ranked_cities = sorted({city_gross[c] - city_refunds[c] for c in city_gross}, reverse=True)
    check(2, set(by_label[2]) == city_gross.keys() and all(
        r["gross_gmv_paise"] == city_gross[city]
        and r["refunded_gmv_paise"] == city_refunds[city]
        and r["numerator"] == city_gross[city] - city_refunds[city]
        and r["city_rank"] == ranked_cities.index(r["numerator"]) + 1
        for city, r in by_label[2].items()
    ) and sum(r["numerator"] for r in by_label[2].values()) == sum(band_gross.values()) - sum(band_refunds.values()),
          "City ranks and totals match distinct P2 refund events attributed to their parents and reconcile to overall net GMV.")
    total = sum(counts.values())
    check(3, all(pair(3, band) == (counts[band], total) for band in ("night", "day"))
          and sum(Fraction(*pair(3, band)) for band in ("night", "day")) == 1,
          "Night and day counts match P2 IST flags and exact shares sum to 100%.")
    check(4, all(pair(4, band) == (band_gross[band], counts[band]) for band in ("night", "day"))
          and sum(Fraction(*pair(4, band)) * counts[band] for band in counts) / total == Fraction(sum(band_gross.values()), total),
          "Gross GMV and order counts reproduce the weighted overall AOV.")
    check(5, all(pair(5, band) == (timely[band], counts[band]) and 0 <= timely[band] <= counts[band]
                 and by_label[5][band]["missing_duration_orders"] == 0 for band in counts),
          "On-time counts independently use the inclusive duration boundary. Both rates are in [0%, 100%] and no canonical duration is missing.")
    check(6, all(
        pair(6, band) == (p3["post_launch"][band]["primary_contribution_after_fixed_q4"], counts[band])
        and by_label[6][band]["fixed_cost_paise"] == p3["post_launch"][band]["fixed_cost_paise"]
        and by_label[6][band]["before_fixed_q4"] == p3["post_launch"][band]["primary_contribution_before_fixed_q4"]
        for band in counts
    ) and by_label[6]["day"]["fixed_cost_paise"] == 0,
          "Counts, variable contribution, one fixed charge per night, and final contribution match the P3 primary scenario.")
    city_contribution = defaultdict(lambda: [0, 0, 0])
    for city, contribution in connection.execute("""
        SELECT city, primary_contribution_before_fixed_q4 FROM finance.order_financials
        WHERE is_post_launch = 1 AND is_night = 1
    """):
        city_contribution[city][0] += contribution
        city_contribution[city][1] += 1
    for city, fixed in connection.execute("SELECT city, fixed_cost_paise FROM finance.store_night_financial_ledger"):
        city_contribution[city][2] += fixed
    ranked_rates = sorted({Fraction(before - 100 * fixed, orders) for before, orders, fixed in city_contribution.values() if orders})
    check(7, set(by_label[7]) == city_contribution.keys() and all(
        pair(7, city) == (before - 100 * fixed, orders)
        and by_label[7][city]["before_fixed_q4"] == before
        and by_label[7][city]["fixed_cost_paise"] == fixed
        and (orders == 0 or (
            by_label[7][city]["city_rank"] == ranked_rates.index(Fraction(before - 100 * fixed, orders)) + 1
            and bool(by_label[7][city]["is_worst_city"])
            == (Fraction(before - 100 * fixed, orders) == ranked_rates[0] < 0)
        ))
        for city, (before, orders, fixed) in city_contribution.items()
    ) and tuple(sum(r[key] for r in by_label[7].values()) for key in ("numerator", "denominator")) == pair(6, "night"),
          "City order economics plus the independent city ledger reconcile to Q6 and reproduce the worst negative margin rank.")
    check(8, pair(8, "night customers") == (sum(n >= 2 for n in customers.values()), len(customers)),
          "Unique P2 night customers supply the denominator and only customers with two or more qualifying orders repeat.")
    check(9, all(pair(9, band) == (band_refunds[band], band_gross[band]) for band in counts)
          and all(0 <= band_refunds[band] <= band_gross[band] for band in counts),
          "Monetary numerator and gross-GMV denominator match independently summed P2 refund event amounts and parent GMV.")
    lineage = dict(connection.execute("SELECT outcome, COUNT(*) FROM canonical.order_lineage GROUP BY outcome"))
    dups = by_label[10]["duplicate rows removed"]
    p1_duplicates = p1["raw_orders"]["duplicates"]
    check(10, dups["exact_surplus_rows"] == lineage.get("exact_duplicate", 0) == p1_duplicates["exact_surplus_rows"]
          and dups["equivalent_surplus_rows"] == lineage.get("equivalent_duplicate", 0) == p1_duplicates["nonidentical_surplus_rows"]
          and dups["numerator"] == dups["exact_surplus_rows"] + dups["equivalent_surplus_rows"],
          "Both duplicate dispositions match P1 and the P2 lineage waterfall. Test exclusions are a separate disposition.")
    raw = dict(connection.execute("SELECT raw_timezone, COUNT(*) FROM canonical.order_lineage GROUP BY raw_timezone"))
    utc = by_label[11]["raw UTC rows"]
    check(11, utc["numerator"] == raw.get("UTC", 0) == p1["timestamps"]["raw_formats"]["UTC"]
          and utc["raw_population_rows"] == sum(raw.values()) == p1["raw_orders"]["rows"],
          "The UTC count uses the entire unfiltered P2 raw lineage and matches P1.")
    assignments, orders = Counter(), Counter()
    ids = set()
    for customer, arm in connection.execute("SELECT customer_id, experiment_group FROM canonical.experiment_assignments"):
        verify(customer not in ids, "Q12 validation failed: duplicate assignment")
        ids.add(customer)
        assignments[arm] += 1
        orders[arm] += customers[customer]
    treatment, control = "free_delivery", "control"
    tr, cr = Fraction(orders[treatment], assignments[treatment]), Fraction(orders[control], assignments[control])
    check(12, sum(assignments.values()) == p2["tables"]["experiment_assignments"]["rows"]
          and dict(assignments) == p1["experiment"]["arm_counts"] and customers.keys() <= ids
          and sum(orders.values()) == counts["night"]
          and all(pair(12, arm) == (orders[arm], assignments[arm]) for arm in assignments)
          and Fraction(*pair(12, "relative lift")) == (tr - cr) / cr,
          "All P1/P2 assignments, including users with zero qualifying orders, are retained. Counts and relative lift match exact Python ratios.")
    return checked
