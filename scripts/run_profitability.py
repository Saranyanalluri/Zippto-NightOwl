"""P8 observed profitability, break-even and conditional operating scenarios."""

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path
from statistics import pstdev
from tempfile import TemporaryDirectory
from time import perf_counter

if __package__:
    from . import profitability_model as model
    from .run_experiment import LAUNCH, WEEKS, digest, read_only, require
    from .verify_answers import ROOT, source_hashes
else:
    import profitability_model as model
    from run_experiment import LAUNCH, WEEKS, digest, read_only, require
    from verify_answers import ROOT, source_hashes


REFUNDS = model.REFUNDS
ZERO, ONE = model.ZERO, model.ONE
TRAIN_END = WEEKS[4]
ECONOMICS_SQL = (
    "order_count", "gmv_paise", "refunded_gmv_paise", "discount_paise", "delivery_fee_paise", "merchandise_revenue_q4",
    "rider_cost_paise", "packaging_cost_paise", *(f"{treatment}_contribution_before_fixed_q4" for treatment in REFUNDS),
)
DEFAULTS = {
    "volume_growth": [.05, .10, .15, .20, .30], "aov_growth": [.05, .10, .15, .20],
    "fixed_reduction": [.10, .20, .30, .40], "rider_reduction": [.05, .10, .15],
    "fee_inr": [5, 10, 15, 20], "price_response_multipliers": {"low": .5, "anchor": 1, "high": 1.75},
    "demand_shocks": [-.10, 0, .10], "cost_shocks": [-.10, 0, .10],
    "avoidability": [0, .5, 1], "recapture": {"none": [0, 0], "limited": [.15, .15], "higher": [.30, .30]},
    "target_response_multipliers": [.5, 1, 1.5],
    "combined": {
        "modest_bundle": {"volume_growth": .10, "aov_growth": .05, "fixed_reduction": .10, "rider_reduction": .05, "fee_inr": 5},
        "efficiency_bundle": {"aov_growth": .10, "fixed_reduction": .20, "rider_reduction": .10, "fee_inr": 10},
    },
    "city_keep_count": 2, "store_keep_count": 8, "weekdays_to_drop": 2,
    "decision": {"stable_profitable_share": .60, "persistent_loss_profitable_share_max": .25,
                 "optimize_growth_max_pct": 20, "optimize_fee_max_inr": 15,
                 "suspension_growth_min_pct": 35, "suspension_fee_min_inr": 35},
}


@dataclass(frozen=True, slots=True)
class Night:
    city: str
    store: str
    day: date
    week: str
    book: model.Economics


def load_config(path):
    user = {} if path is None else read_json(path)
    require(not (set(user) - set(DEFAULTS)), "Unknown scenario configuration key")
    config = {**DEFAULTS, **user}
    config["decision"] = {**DEFAULTS["decision"], **config["decision"]}
    require(set(config["price_response_multipliers"]) == {"low", "anchor", "high"},
            "Price-response names must be low, anchor, and high")
    require(set(config["recapture"]) == {"none", "limited", "higher"}
            and all(len(value) == 2 for value in config["recapture"].values()), "Invalid recapture configuration")
    require(set(config["decision"]) == set(DEFAULTS["decision"]), "Unknown decision threshold")
    require(all(config[name] for name in ("volume_growth", "aov_growth", "fixed_reduction", "rider_reduction", "fee_inr",
                                           "demand_shocks", "cost_shocks", "avoidability", "target_response_multipliers", "combined")),
            "Scenario families require at least one setting")
    require(0 in config["demand_shocks"] and 0 in config["cost_shocks"] and 0 in config["avoidability"]
            and .5 in config["avoidability"] and config["recapture"]["none"] == [0, 0],
            "Include zero shocks, zero and 50% avoidability, and the no-recapture reference")
    require(0 < config["city_keep_count"] <= 4 and 0 < config["store_keep_count"] <= 16
            and 0 < config["weekdays_to_drop"] < 5, "Invalid operating policy size")
    return config


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), parse_float=D)


def group(entries, key):
    grouped = defaultdict(list)
    for item in entries:
        grouped[key(item)].append(item)
    return dict(sorted(grouped.items()))


def books(entries):
    return model.total(item.book for item in entries)


def load_economics(financial, canonical):
    cols = ", ".join(ECONOMICS_SQL)
    sums = ", ".join(f"SUM({name})" for name in ECONOMICS_SQL)
    with read_only(financial) as db:
        db.execute("ATTACH DATABASE ? AS canonical", (canonical.resolve().as_uri() + "?mode=ro",))
        nights = [
            Night(city, store, date.fromisoformat(day), week, model.Economics(*value, nights=1))
            for city, store, day, week, *value in db.execute(f"""
                SELECT city, store_id, ist_date, week_start_ist, {cols}, fixed_cost_paise
                FROM store_night_financial_ledger ORDER BY ist_date, store_id
            """)
        ]
        hours = [(city, store, hour, model.Economics(*value)) for city, store, hour, *value in db.execute(f"""
            SELECT city, store_id, ist_hour, {sums} FROM order_financials
            WHERE is_post_launch = 1 AND is_night = 1 GROUP BY city, store_id, ist_hour
            ORDER BY city, store_id, ist_hour
        """)]
        day_receivers = {city: model.Economics(*value) for city, *value in db.execute(f"""
            SELECT city, {sums} FROM order_financials
            WHERE is_post_launch = 1 AND is_night = 0 AND ist_date >= ? GROUP BY city ORDER BY city
        """, (TRAIN_END.isoformat(),))}
        # QUALIFY each order's arm by the canonical customer key, without overhead.
        arm_sums = ", ".join(f"SUM(o.{name})" for name in ECONOMICS_SQL)
        arms = {arm: model.Economics(*value) for arm, *value in db.execute(f"""
            SELECT a.experiment_group, {arm_sums} FROM order_financials AS o
            JOIN canonical.experiment_assignments AS a USING(customer_id)
            WHERE o.is_post_launch = 1 AND o.is_night = 1 GROUP BY a.experiment_group
        """)}
    return nights, hours, day_receivers, arms


def describe(book, *, include_fixed=True):
    div = model.divide
    row = {
        "orders": book.orders, "store_nights": book.nights if include_fixed else None,
        "avg_orders_per_store_night": div(book.orders, book.nights) if include_fixed else None,
        "gross_gmv_paise": book.gross, "refund_paise": book.refunds, "net_gmv_paise": book.gross - book.refunds,
        "aov_inr": div(book.gross, book.orders * 100), "discount_paise": book.discount,
        "delivery_fee_paise": book.fee, "merchandise_revenue_q4": book.merchandise,
        "rider_cost_paise": book.rider, "packaging_cost_paise": book.packaging,
        "fixed_cost_paise": book.fixed if include_fixed else None,
        "fixed_cost_attribution": "store-night ledger" if include_fixed else "unallocated at hour grain",
    }
    for refund in REFUNDS:
        before = book.before(refund)
        row[f"{refund}_before_fixed_q4"] = before
        row[f"{refund}_before_fixed_inr_per_order"] = div(before, book.orders * 10000)
        row[f"{refund}_after_fixed_q4"] = book.after(refund) if include_fixed else None
        row[f"{refund}_after_fixed_inr_per_order"] = div(book.after(refund), book.orders * 10000) if include_fixed else None
    return row


def stability(entries):
    values = [n.book.after() for n in entries]
    by_week = group(entries, lambda n: n.week)
    positive = sum(value > 0 for value in values)
    losing = sum(value < 0 for value in values)
    weekly = [books(rows).after() for rows in by_week.values()]
    loss_weeks = sum(value < 0 for value in weekly)
    profit_weeks = sum(value > 0 for value in weekly)
    pattern = ("persistent_weekly_losses" if weekly and loss_weeks == len(weekly) else
               "positive_every_observed_week" if weekly and profit_weeks == len(weekly) else "mixed_or_break_even_weeks")
    return {"profitable_store_nights": positive, "loss_store_nights": losing, "break_even_store_nights": len(values) - positive - losing,
            "profitable_night_pct": model.divide(100 * positive, len(values)),
            "profitable_weeks": profit_weeks, "loss_weeks": loss_weeks, "observed_performance_pattern": pattern,
            "weeks": len(weekly), "night_contribution_sd_inr": D(str(pstdev(values))).scaleb(-4) if values else None,
            "best_week_q4": max(weekly, default=None), "worst_week_q4": min(weekly, default=None)}


def group_rows(nights):
    city_groups, store_groups = (group(nights, key) for key in (lambda n: n.city, lambda n: n.store))
    overall = books(nights)
    require(model.total(books(v) for v in city_groups.values()) == overall, "City ledger does not reconcile")
    require(model.total(books(v) for v in store_groups.values()) == overall, "Store ledger does not reconcile")
    city_rows = [{"city": key, **describe(books(value)), **stability(value)} for key, value in city_groups.items()]
    store_books = {key: books(value) for key, value in store_groups.items()}
    store_total_rank = {key: rank for rank, key in enumerate(sorted(store_books, key=lambda k: (-store_books[k].after(), k)), 1)}
    store_unit_rank = {key: rank for rank, key in enumerate(sorted(store_books, key=lambda k: (
        not store_books[k].orders, -Fraction(store_books[k].after(), store_books[k].orders or 1), k)), 1)}
    gross_loss = -sum(min(0, value.after()) for value in store_books.values())
    store_rows = []
    for key, value in store_groups.items():
        for label, sample in (
            ("all", value), ("weekday", [n for n in value if n.day.weekday() < 5]), ("weekend", [n for n in value if n.day.weekday() >= 5]),
        ):
            aggregate = books(sample)
            store_rows.append({"store_id": key, "city": value[0].city, "day_group": label,
                               "total_contribution_rank": store_total_rank[key] if label == "all" else None,
                               "unit_contribution_rank": store_unit_rank[key] if label == "all" else None,
                               "share_of_loss_making_stores_gross_loss_pct": model.divide(100 * max(0, -aggregate.after()), gross_loss)
                               if label == "all" else None,
                               **describe(aggregate), **stability(sample)})
    weekly = []
    for grain, groups in (("overall", {"all": nights}), ("city", city_groups), ("store", store_groups)):
        for key, entries in groups.items():
            for week, rows in group(entries, lambda n: n.week).items():
                weekly.append({"grain": grain, "key": key, "week_start_ist": week, **describe(books(rows)), **stability(rows)})
    return city_groups, store_groups, city_rows, store_rows, weekly


def hour_rows(hours):
    grouped = defaultdict(list)
    for city, store, hour, book in hours:
        for grain, key in (("overall", "all"), ("city", city), ("store", store)):
            grouped[grain, key, hour].append(book)
    return [{"grain": grain, "key": key, "ist_hour": hour, **describe(model.total(values), include_fixed=False)}
            for (grain, key, hour), values in sorted(grouped.items())]


def waterfall(book, margin):
    # Gross and discount are paise, the bridge is exact q4.
    pieces = {
        "margin_on_gross_gmv_q4": int(book.gross * 100 * margin),
        "discount_impact_q4": -int(book.discount * 100 * margin),
        "delivery_fee_q4": 100 * book.fee,
        "rider_q4": -100 * book.rider, "packaging_q4": -100 * book.packaging, "fixed_q4": -100 * book.fixed,
    }
    require(pieces["margin_on_gross_gmv_q4"] + pieces["discount_impact_q4"] == book.merchandise,
            "Merchandise revenue does not reconcile to the documented rate")
    rows = {}
    for treatment in REFUNDS:
        adjustment = book.before(treatment) - (book.merchandise + 100 * (book.fee - book.rider - book.packaging))
        rows[treatment] = {**pieces, "refund_adjustment_q4": adjustment, "contribution_after_fixed_q4": book.after(treatment)}
        require(sum(pieces.values()) + adjustment == book.after(treatment), "Waterfall does not reconcile")
    return rows


def validate(nights, hours, arms, report_dir, total_book):
    p3 = read_json(report_dir / "financial_reconciliation.json")
    p4 = read_json(report_dir / "answer_table.json")
    p5 = read_json(report_dir / "verification_results.json")
    require(p5["status"] == "passed" and set(p5["matched_questions"]) == set(range(1, 13)), "Missing independent P5 validation")
    p3_night = p3["post_launch"]["night"]
    for column, field in zip(ECONOMICS_SQL, ("orders", "gross", "refunds", "discount", "fee", "merchandise", "rider", "packaging", *REFUNDS)):
        require(p3_night[column] == getattr(total_book, field), f"P8 differs from P3 on {column}")
    require(p3_night["fixed_cost_paise"] == total_book.fixed, "P8 fixed cost differs from P3")
    require(len({(n.store, n.day) for n in nights}) == len(nights) == p3["datasets"]["store_night_financial_ledger"]["rows"] == 896
            and len({n.store for n in nights}) == 16, "Unexpected store-night calendar")
    require(model.total(b for _, _, _, b in hours) == replace(total_book, fixed=0, nights=0),
            "Hour-order totals do not reconcile to ledger variable economics")
    require(model.total(arms.values()) == replace(total_book, fixed=0, nights=0), "Experiment night economics do not reconcile")
    questions = {q["number"]: {r["label"]: r for r in q["results"]} for q in p4["questions"]}
    require((questions[6]["night"]["numerator"], questions[6]["night"]["denominator"]) ==
            (total_book.after(), total_book.orders), "P8 differs from Q6 night contribution")
    require((questions[9]["night"]["numerator"], questions[9]["night"]["denominator"]) ==
            (total_book.refunds, total_book.gross), "P8 differs from Q9 night refunds")
    for key, values in group(nights, lambda n: n.city).items():
        book = books(values)
        require((questions[7][key]["numerator"], questions[7][key]["denominator"]) ==
                (book.after(), book.orders), f"P8 differs from Q7 for {key}")
    return {"p3_night_metrics": True, "p4_q6_q7_q9": True, "p5_verified_answers_preserved": True,
            "hour_variable_reconciliation": True, "eligible_store_nights": len(nights), "night_enabled_stores": 16}


def operation_scenarios(book, margin, config, anchor):
    plans = [("current", "A_current", "none", model.Scenario())]
    for family, column in (("B_volume", "volume_growth"), ("C_aov", "aov_growth"),
                           ("D_fixed", "fixed_reduction"), ("E_rider", "rider_reduction")):
        for value in config[column]:
            plans.append((f"{family}_{value}", family, "none", model.Scenario(**{column: model.decimals(value)})))
    for fee in config["fee_inr"]:
        for name, multiple in config["price_response_multipliers"].items():
            plans.append((f"fee_{fee}_{name}", "F_pricing", name,
                          model.Scenario(fee_inr=model.decimals(fee), fee_demand_response=anchor * model.decimals(multiple))))
    for label, settings in config["combined"].items():
        for name, multiple in config["price_response_multipliers"].items():
            plans.append((f"{label}_{name}", "I_combined", name,
                          model.Scenario(**{k: model.decimals(v) for k, v in settings.items()},
                                         fee_demand_response=anchor * model.decimals(multiple))))
    rows = []
    for key, family, price_type, scenario in plans:
        for refund in REFUNDS:
            rows.append({"scenario": key, "family": family, "scope": "all_8_weeks", "refund_treatment": refund,
                         "price_response": price_type, **asdict(scenario), **model.simulate(book, refund, margin, scenario)})
            if family in ("A_current", "I_combined"):
                for demand in map(model.decimals, config["demand_shocks"]):
                    for cost in map(model.decimals, config["cost_shocks"]):
                        if not demand and not cost:
                            continue
                        stress = replace(scenario, demand_shock=demand, variable_cost_shock=cost)
                        rows.append({"scenario": key, "family": family, "scope": "all_8_weeks",
                                     "refund_treatment": refund, "price_response": price_type, **asdict(stress),
                                     **model.simulate(book, refund, margin, stress)})
    for refund in REFUNDS:
        row = next(r for r in rows if r["scenario"] == "current" and r["refund_treatment"] == refund)
        require(row["projected_night_orders"] == book.orders and row["channel_contribution_q4"] == book.after(refund),
                f"Scenario baseline mismatch for {refund}")
    return rows


def pricing_anchor(arms, experiment):
    paid = arms["control"]
    require(paid.orders > 0 and paid.fee > 0, "A positive observed control fee is required for the pricing reference")
    t = experiment["integrity"]["arms"]["free_delivery"]["assigned_users"]
    c = experiment["integrity"]["arms"]["control"]["assigned_users"]
    require(arms["free_delivery"].orders == experiment["integrity"]["arms"]["free_delivery"]["night_orders"]
            and arms["control"].orders == experiment["integrity"]["arms"]["control"]["night_orders"],
            "Pricing evidence disagrees with P6 ITT volumes")
    paid_fee = D(paid.fee) / (100 * paid.orders)
    free_to_paid_contrast = model.ONE - (D(paid.orders) / c) / (D(arms["free_delivery"].orders) / t)
    require(free_to_paid_contrast > 0, "Observed experiment contrast cannot anchor a positive demand decrement")
    return {"control_recorded_fee_inr_per_night_order": paid_fee, "free_to_paid_volume_contrast": free_to_paid_contrast,
            "central_sensitivity_per_inr": free_to_paid_contrast / paid_fee,
            "p6_relative_lift_percent": experiment["primary"]["relative_lift"]["percent"],
            "p6_relative_lift_ci_lower": experiment["primary"]["relative_lift"]["ci_lower_percent"],
            "p6_relative_lift_ci_upper": experiment["primary"]["relative_lift"]["ci_upper_percent"]}


def targeted_scenarios(book, arms, experiment, customer_segments, retention, config):
    with customer_segments.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        people = 0
        treated = 0
        keep = 0
        for row in reader:
            people += 1
            if row["experiment_arm"] == "free_delivery":
                treated += 1
                keep += row["pre_segment"] == "previously_frequent"
    t = experiment["integrity"]["arms"]["free_delivery"]["assigned_users"]
    c = experiment["integrity"]["arms"]["control"]["assigned_users"]
    require(treated == t and people == t + c == retention["assigned_users"], "P7 targeting population differs from P6")
    require(retention["behaviour"]["night_orders"] == book.orders, "P7 night volume differs from P3")
    withdraw = treated - keep
    treated_book = arms["free_delivery"]
    control_book = arms["control"]
    p6 = {row["metric"]: row for row in experiment["economics"] if row["kind"] == "incremental"}
    rows = []
    for refund in REFUNDS:
        for multiplier in map(model.decimals, config["target_response_multipliers"]):
            require(multiplier >= ZERO, "Negative target response multiplier")
            orders_removed = withdraw * multiplier * (D(treated_book.orders) / t - D(control_book.orders) / c)
            effect = withdraw * multiplier * (D(control_book.before(refund)) / c - D(treated_book.before(refund)) / t)
            target_before = book.before(refund) + effect
            require(book.orders - orders_removed >= ZERO, "Targeted scenario implies negative demand")
            broader = p6[f"{refund}_contribution"]
            rows.append({"scenario": "retain_offer_previously_frequent_only", "family": "G_targeted", "scope": "all_8_weeks",
                         "refund_treatment": refund, "target_response_multiplier": multiplier, "eligible_treated_retained": keep,
                         "treated_users_moved_to_control_terms": withdraw, "projected_night_orders": book.orders - orders_removed,
                         "projected_before_fixed_q4": target_before, "remaining_fixed_q4": book.fixed * 100,
                         "projected_night_contribution_q4": target_before - book.fixed * 100,
                         "channel_contribution_q4": target_before - book.fixed * 100, "delta_vs_matched_baseline_q4": effect,
                         "separate_p6_all_orders_contribution_delta_inr": -withdraw * multiplier * broader["per_assigned_user_effect"],
                         "separate_p6_all_orders_delta_ci_lower_inr": -withdraw * multiplier * broader["per_assigned_user_ci_upper"],
                         "separate_p6_all_orders_delta_ci_upper_inr": -withdraw * multiplier * broader["per_assigned_user_ci_lower"]})
    return rows


def fit_policies(training, config):
    """Select policies from the first four weeks only."""
    def score(values):
        return Fraction(books(values).after(), len(values))
    def strongest(key, count):
        groups = group(training, key)
        return sorted(groups, key=lambda k: (-score(groups[k]), k))[:count]
    weekdays = group([n for n in training if n.day.weekday() < 5], lambda n: n.day.weekday())
    return {
        "retain_all": {"type": "all"},
        "stronger_cities": {"type": "city", "retained": strongest(lambda n: n.city, config["city_keep_count"])},
        "stronger_stores": {"type": "store", "retained": strongest(lambda n: n.store, config["store_keep_count"])},
        "reduce_operating_nights": {"type": "weekday", "closed_weekdays": sorted(
            weekdays, key=lambda day: (score(weekdays[day]), day))[:config["weekdays_to_drop"]]},
        "suspend_all": {"type": "none"},
    }


def keeps(night, policy):
    if policy["type"] == "all":
        return True
    if policy["type"] in ("city", "store"):
        return getattr(night, policy["type"]) in policy["retained"]
    if policy["type"] == "weekday":
        return night.day.weekday() not in policy["closed_weekdays"]
    return False


def partitions(entries, policy, day_receivers):
    retained = [night for night in entries if keeps(night, policy)]
    closed = [night for night in entries if not keeps(night, policy)]
    receivers = {(n.city, n.day) for n in retained}
    retained_by_city = group(retained, lambda n: n.city)
    sources = [
        (sum(n.book.orders for n in rows if (n.city, n.day) in receivers), sum(n.book.orders for n in rows),
         books(retained_by_city.get(city, ())), day_receivers.get(city, model.Economics()))
        for city, rows in group(closed, lambda n: n.city).items()
    ]
    return books(retained), books(closed), sources


def selective_scenarios(holdout, policies, config, day_receivers):
    rows = []
    for label, policy in policies.items():
        kept, removed, sources = partitions(holdout, policy, day_receivers)
        require(kept + removed == books(holdout), "Selective policy does not partition the eligible ledger")
        for treatment in REFUNDS:
            for avoidability in map(model.decimals, config["avoidability"]):
                for capture, rates in config["recapture"].items():
                    for demand in map(model.decimals, config["demand_shocks"]):
                        for cost in map(model.decimals, config["cost_shocks"]):
                            if label == "retain_all" and (avoidability or capture != "none" or demand or cost):
                                continue
                            night_ratio, day_ratio = map(model.decimals, rates)
                            rows.append({"scenario": label, "family": "H_selective", "scope": "holdout_weeks_5_8",
                                         "refund_treatment": treatment, "avoidability": avoidability, "recapture_case": capture,
                                         "night_recapture_rate": night_ratio, "day_recapture_rate": day_ratio,
                                         "demand_shock": demand, "variable_cost_shock": cost,
                                         "retained_store_nights": kept.nights, "closed_store_nights": removed.nights,
                                         "eligible_removed_orders_for_night_recapture": sum(s[0] for s in sources),
                                         **model.selective_result(kept, removed, sources, treatment, avoidability,
                                                                  night_ratio, day_ratio, demand, cost)})
    for refund in REFUNDS:
        baseline = next(r for r in rows if r["scenario"] == "retain_all" and r["refund_treatment"] == refund)
        require(baseline["channel_contribution_q4"] == books(holdout).after(refund),
                "Selective baseline mismatch on holdout weeks")
    return rows


def classify(entries, thresholds, margin):
    book = books(entries)
    metric = model.break_even(book, "primary", margin)
    pct = stability(entries)["profitable_night_pct"]
    growth, fee = metric["volume_growth_pct"], metric["required_fee_increase_inr"]
    if book.after() >= 0 and pct >= 100 * model.decimals(thresholds["stable_profitable_share"]):
        return "Continue"
    if book.after() < 0 and (growth is not None and growth <= thresholds["optimize_growth_max_pct"]
                            or fee is not None and fee <= thresholds["optimize_fee_max_inr"]):
        return "Optimize"
    if (book.after() < 0 and pct <= 100 * model.decimals(thresholds["persistent_loss_profitable_share_max"])
            and (growth is None or growth >= thresholds["suspension_growth_min_pct"])
            and (fee is None or fee >= thresholds["suspension_fee_min_inr"])):
        return "Consider temporary suspension"
    return "Controlled pilot"


def decision_rows(nights, config, margin):
    rows = []
    for grain, groups in (("city", group(nights, lambda n: n.city)), ("store", group(nights, lambda n: n.store))):
        for key, sample in groups.items():
            training = [n for n in sample if n.day < TRAIN_END]
            testing = [n for n in sample if n.day >= TRAIN_END]
            action = classify(training, config["decision"], margin)
            holdout = classify(testing, config["decision"], margin)
            train_book, test_book = books(training), books(testing)
            stability_train, stability_test = stability(training), stability(testing)
            rows.append({
                "grain": grain, "key": key, "city": sample[0].city, "train_action": action, "holdout_same_rule_action": holdout,
                "stable_classification": action == holdout, "train_contribution_q4": train_book.after(),
                "holdout_contribution_q4": test_book.after(),
                "train_profitable_night_pct": stability_train["profitable_night_pct"],
                "holdout_profitable_night_pct": stability_test["profitable_night_pct"],
                "train_break_even_volume_growth_pct": model.break_even(train_book, "primary", margin)["volume_growth_pct"],
                "holdout_break_even_volume_growth_pct": model.break_even(test_book, "primary", margin)["volume_growth_pct"],
            })
    return rows


def readout_money(q4):
    amount = D(q4).scaleb(-4)
    return f"{'−' if amount < 0 else ''}₹{abs(amount):,.2f}"


def number(value, digits=2):
    return "unavailable" if value is None else f"{value:,.{digits}f}"


def find_scenario(rows, key, refund="primary", **criteria):
    return next(row for row in rows if row["scenario"] == key and row["refund_treatment"] == refund
                and all(row.get(k) == v for k, v in criteria.items()))


def recommendations(rows, config):
    primary = [r for r in rows if r["refund_treatment"] == "primary"]
    bundle = [r for r in primary if r["family"] == "I_combined" and r["price_response"] == "anchor"
              and r["demand_shock"] == r["variable_cost_shock"] == 0]
    chosen = max(bundle, key=lambda r: r["channel_contribution_q4"])
    bundle_family = chosen["scenario"].rsplit("_", 1)[0]
    bundle_all = [r["channel_contribution_q4"] for r in rows if r["family"] == "I_combined"
                  and r["scenario"].rsplit("_", 1)[0] == bundle_family]
    target = find_scenario(rows, "retain_offer_previously_frequent_only", target_response_multiplier=model.decimals(
        min(config["target_response_multipliers"], key=lambda value: abs(value - 1))))
    candidates = [find_scenario(rows, key, avoidability=D(".5"), recapture_case="none", demand_shock=ZERO, variable_cost_shock=ZERO)
                  for key in ("stronger_cities", "stronger_stores", "reduce_operating_nights")]
    closure = max(candidates, key=lambda row: row["delta_vs_matched_baseline_q4"])
    closure_zero_avoid = find_scenario(rows, closure["scenario"], avoidability=ZERO, recapture_case="none",
                                     demand_shock=ZERO, variable_cost_shock=ZERO)
    easiest = max([row for row in primary if row["family"] in ("C_aov", "D_fixed", "E_rider")],
                  key=lambda row: row["channel_contribution_q4"])
    actions = [
        {
            "rank": 1, "recommendation": "Validate unit economics with a controlled operating and pricing bundle",
            "scenario": chosen["scenario"], "scope": "eight-week historical replay",
            "assumed_delta_q4": chosen["delta_vs_matched_baseline_q4"],
            "modeled_result_q4": chosen["channel_contribution_q4"],
            "refund_and_stress_result_range_q4": [min(bundle_all), max(bundle_all)],
            "operating_change": f"Test +{number(chosen['aov_growth'] * 100)}% basket value, "
                                f"−{number(chosen['rider_reduction'] * 100)}% rider cost, "
                                f"−{number(chosen['fixed_reduction'] * 100)}% fixed cost and ₹{number(chosen['fee_inr'])} additional fee revenue per order"
                                + (f", with a separate +{number(chosen['volume_growth'] * 100)}% demand initiative." if chosen["volume_growth"]
                                   else "."),
            "assumptions_risk": "Modeled gains stack and the experimental price reference is approximate. Basket, fee and cost changes may interact.",
            "customer_impact": "Higher fees or basket requirements can reduce access. Cost changes can affect delivery reliability and rider availability.",
            "success_metrics": "Contribution after fixed costs, orders per operating night, fee response, on-time delivery and repeat purchasing.",
            "monitoring": "Four-week controlled pilot, with weekly review and comparison against a holdout.",
        }, {
            "rank": 2, "recommendation": "Run a targeted-offer holdout before replacing blanket free delivery",
            "scenario": target["scenario"], "scope": "eight-week historical replay",
            "assumed_delta_q4": target["delta_vs_matched_baseline_q4"],
            "modeled_result_q4": target["channel_contribution_q4"],
            "operating_change": "Retain the offer for previously frequent customers within the current treatment population, and test the remaining cohort against a randomized holdout.",
            "assumptions_risk": "Uses the average experimental response for users leaving the offer. Pre-launch frequency is an eligibility rule and does not establish that the subgroup responds differently.",
            "customer_impact": "Some customers lose the offer. Monitor access, night ordering and total purchasing among users no longer eligible.",
            "success_metrics": "Incremental contribution per assigned user, night conversion, day orders, eight-week repeat trajectory and customer complaints.",
            "monitoring": "Four-week interim review with an eight-week retention follow-up.",
        }, {
            "rank": 3, "recommendation": "Pilot the strongest selective policy only after confirming avoidable costs",
            "scenario": closure["scenario"], "scope": "four-week holdout replay",
            "assumed_delta_q4": closure["delta_vs_matched_baseline_q4"],
            "modeled_result_q4": closure["channel_contribution_q4"],
            "delta_with_zero_avoidability_q4": closure_zero_avoid["delta_vs_matched_baseline_q4"],
            "avoidability_to_match_baseline_pct": closure["avoidability_to_match_baseline_pct"],
            "operating_change": "Use the frozen early-window selection as a small reversible capacity or operating-hours test.",
            "assumptions_risk": "Reference uses 50% avoidability and zero recapture. Recheck staffing, rent, and contract commitments before counting any savings.",
            "customer_impact": "Night availability may fall in affected areas or days. Demand may be lost, switch to day or transfer where capacity exists.",
            "success_metrics": "Realized avoidable cost, lost and recaptured orders, incremental channel contribution, availability and cancellations.",
            "monitoring": "Four-week matched holdout, with weekly access and contribution review.",
        }, {
            "rank": 4, "recommendation": "Price the largest single operating lever before committing",
            "scenario": easiest["scenario"], "scope": "eight-week historical replay",
            "assumed_delta_q4": easiest["delta_vs_matched_baseline_q4"],
            "modeled_result_q4": easiest["channel_contribution_q4"],
            "operating_change": "Assess whether the best modeled non-pricing basket or cost change is operationally attainable.",
            "assumptions_risk": "This is the largest of the tested levels, not an estimate of an achievable change. Other operating conditions are held fixed.",
            "customer_impact": "Review assortment, shift coverage and fulfillment speed before changing cost or basket targets.",
            "success_metrics": "Realized basket value and margin, fulfillment cost, on-time share and staffing coverage.",
            "monitoring": "Two-week feasibility check followed by a four-week measured pilot if viable.",
        },
    ]
    ordered = [actions[index] for index in (0, 3, 1, 2)]
    return [{**action, "rank": rank} for rank, action in enumerate(ordered, 1)]


def profitability_report(result):
    observed = result["overall"]
    bridge = result["waterfall"]["primary"]
    lines = [
        "# P8 Night profitability", "",
        "Historical P3 primary economics with since-launch delivered night orders and the independently constructed operating ledger. "
        "Refunds follow their parent orders. The [methodology](../docs/SCENARIO_METHODOLOGY.md) documents scope, units and alternative treatments.", "",
        f"**{observed['orders']:,} orders** across {observed['store_nights']} eligible store-nights. "
        f"Gross GMV **{readout_money(observed['gross_gmv_paise'] * 100)}**, net GMV **{readout_money(observed['net_gmv_paise'] * 100)}**, "
        f"gross AOV **₹{observed['aov_inr']:.2f}**, and {observed['avg_orders_per_store_night']:.2f} orders per store-night.", "",
        "| Contribution waterfall | INR |", "| --- | ---: |",
    ]
    for field in ("margin_on_gross_gmv_q4", "discount_impact_q4", "delivery_fee_q4", "refund_adjustment_q4", "rider_q4", "packaging_q4"):
        lines.append(f"| {field.removesuffix('_q4').replace('_', ' ')} | {readout_money(bridge[field])} |")
    lines += [
        f"| **Contribution before fixed costs** | **{readout_money(observed['primary_before_fixed_q4'])}** |",
        f"| Night operating cost | {readout_money(bridge['fixed_q4'])} |",
        f"| **Contribution after fixed costs** | **{readout_money(observed['primary_after_fixed_q4'])}** |",
        "",
        f"Variable contribution was ₹{observed['primary_before_fixed_inr_per_order']:.2f} per order and overhead was "
        f"₹{D(observed['fixed_cost_paise']) / (100 * observed['orders']):.2f} per order on an aggregate basis. "
        "Positive variable contribution failed to cover the operating ledger. Rider cost was the largest modeled variable expense.",
        "",
        "| City | Orders | Gross AOV (INR) | Contribution after fixed | Per order (INR) | Profitable store-nights |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in sorted(result["city"], key=lambda row: -row["primary_after_fixed_q4"]):
        lines.append(f"| {row['city']} | {row['orders']:,} | {row['aov_inr']:.2f} | {readout_money(row['primary_after_fixed_q4'])} | "
                     f"{row['primary_after_fixed_inr_per_order']:.2f} | {row['profitable_store_nights']}/{row['store_nights']} |")
    concentration = sorted(result["city"], key=lambda row: row["primary_after_fixed_q4"])[:2]
    worst_losses = sum(row["primary_after_fixed_q4"] for row in concentration)
    share = model.divide(100 * worst_losses, observed["primary_after_fixed_q4"])
    if share is not None and observed["primary_after_fixed_q4"] < 0:
        lines += ["", f"{' and '.join(row['city'] for row in concentration)} account for {share:.1f}% of net night losses. "
                  "Their lower order volumes leave substantially more fixed cost per delivered order."]
    lines += ["", "## Store operations", "",
              "| Total rank | Store | City | Per-order rank | Orders/night | Contribution | Profitable nights | Loss weeks |",
              "| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in sorted((r for r in result["store"] if r["day_group"] == "all"), key=lambda r: r["total_contribution_rank"]):
        lines.append(f"| {row['total_contribution_rank']} | {row['store_id']} | {row['city']} | {row['unit_contribution_rank']} | "
                     f"{row['avg_orders_per_store_night']:.2f} | {readout_money(row['primary_after_fixed_q4'])} | "
                     f"{row['profitable_store_nights']}/{row['store_nights']} | {row['loss_weeks']}/{row['weeks']} |")
    lines += [
        "", f"**{observed['profitable_store_nights']} profitable** and **{observed['loss_store_nights']} loss-making** store-nights, "
        f"with {observed['break_even_store_nights']} at break-even. "
        f"{result['persistent_loss_stores']} stores lost money in every observed week. "
        f"The four largest loss-making stores account for {result['top_four_gross_loss_share_pct']:.1f}% of gross store losses "
        "before gains from profitable stores. See [store economics](store_economics.csv) for ranks, variability and per-store weekday and weekend metrics.", "",
        "| Day group | Nights | Average orders/night | After fixed | Profitable nights |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for kind, row in result["day_groups"].items():
        lines.append(f"| {kind} | {row['store_nights']} | {row['avg_orders_per_store_night']:.2f} | "
                     f"{readout_money(row['primary_after_fixed_q4'])} | {row['profitable_store_nights']} |")
    lines += ["", "## Weekly and hourly economics", "",
              "| Week start IST | Orders | After fixed |", "| --- | ---: | ---: |"]
    for row in result["weekly"]:
        if row["grain"] == "overall":
            lines.append(f"| {row['week_start_ist']} | {row['orders']:,} | {readout_money(row['primary_after_fixed_q4'])} |")
    lines += ["", "| IST hour | Orders | Contribution before fixed | Variable contribution/order (INR) |",
              "| ---: | ---: | ---: | ---: |"]
    for row in result["hourly"]:
        if row["grain"] == "overall":
            lines.append(f"| {row['ist_hour']:02d} | {row['orders']:,} | {readout_money(row['primary_before_fixed_q4'])} | "
                         f"{row['primary_before_fixed_inr_per_order']:.2f} |")
    lines += ["", "Hour rows carry only order-level contribution. The store-night ledger retains all applicable overhead.", "",
              "| Refund treatment | Night contribution after fixed |", "| --- | ---: |"]
    lines.extend(f"| {name} | {readout_money(row['contribution_after_fixed_q4'])} |" for name, row in result["waterfall"].items())
    return "\n".join(lines) + "\n"


def break_even_report(result):
    lines = [
        "# Night-service break-even", "",
        "These are independent, one-lever thresholds over the observed operating calendar. "
        "Volume holds realized unit economics constant. AOV and fee thresholds hold volume constant, with unchanged recorded discount and refund amounts per order. "
        "The pricing simulation separately imposes demand loss. The CSV gives all 16 stores and all four refund treatments.", "",
        "| Market | Refund treatment | Required orders/night | Extra orders | Growth | Required variable INR/order | Extra AOV INR | Extra fee INR | Fixed cut | Rider cut |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["break_even"]:
        if row["grain"] == "store":
            continue
        lines.append(f"| {row['key']} | {row['refund_treatment']} | {number(row['required_orders_per_store_night'])} | "
                     f"{number(row['additional_orders'], 0)} | {number(row['volume_growth_pct'])}% | "
                     f"{number(row['required_variable_inr_per_order'])} | {number(row['required_aov_increase_inr'])} | "
                     f"{number(row['required_fee_increase_inr'])} | {number(row['required_fixed_cost_reduction_pct'])}% | "
                     f"{number(row['required_rider_reduction_pct'])}% |")
    lines += ["", "Integer order thresholds are rounded up at the market's aggregate study volume. "
              "Each threshold was checked against the exact rational per-order contribution, including verifying that one fewer order fails when applicable. "
              "A volume threshold is unavailable if observed unit contribution is nonpositive or no orders identify a unit margin. "
              "Cost reductions above 100% are explicitly infeasible as standalone actions.", ""]
    return "\n".join(lines)


def scenario_report(result, rows):
    anchor = result["pricing_anchor"]
    base = [row for row in rows if row["refund_treatment"] == "primary" and row["family"] not in ("G_targeted", "H_selective")
            and row["demand_shock"] == row["variable_cost_shock"] == 0]
    lines = [
        "# P8 Scenario analysis and decision intelligence", "",
        "The projections in this report are mechanical replays of observed eight-week or holdout economics. "
        "Amounts are in INR. They describe assumed changes and neither estimate a future forecast nor observe intervention outcomes.", "",
        "## Individual levers and combinations", "",
        f"The P6 free-versus-control night order lift was {anchor['p6_relative_lift_percent']:.2f}% per assigned user "
        f"(95% CI {anchor['p6_relative_lift_ci_lower']:.2f}% to {anchor['p6_relative_lift_ci_upper']:.2f}%). "
        f"Control orders carried an average recorded fee of ₹{anchor['control_recorded_fee_inr_per_night_order']:.2f}. "
        f"The central response uses the free-to-paid relative volume contrast of {100*anchor['free_to_paid_volume_contrast']:.2f}% divided by that fee. "
        "The resulting low, anchor and high slopes are hypothetical local stresses, with no estimate of a general price elasticity curve.", "",
        "| Family | Best tested setting under primary economics | Night contribution | Improvement from observed |",
        "| --- | --- | ---: | ---: |",
    ]
    for family in ("A_current", "B_volume", "C_aov", "D_fixed", "E_rider", "F_pricing", "I_combined"):
        sample = [row for row in base if row["family"] == family and row["price_response"] in ("none", "anchor")]
        best = max(sample, key=lambda row: row["channel_contribution_q4"])
        lines.append(f"| {family} | {best['scenario']} | {readout_money(best['channel_contribution_q4'])} | "
                     f"{readout_money(best['delta_vs_matched_baseline_q4'])} |")
    lines += ["", "| Added fee per order | Low response result | Central result | High response result |", "| ---: | ---: | ---: | ---: |"]
    for fee in sorted({row["fee_inr"] for row in base if row["family"] == "F_pricing"}):
        settings = {row["price_response"]: row for row in base if row["family"] == "F_pricing" and row["fee_inr"] == fee}
        lines.append(f"| ₹{fee} | " + " | ".join(readout_money(settings[key]["channel_contribution_q4"])
                                                  for key in ("low", "anchor", "high")) + " |")
    lines += [
        "", "## Selective operations", "",
        "Selections were fitted on weeks 1–4 and frozen. Weeks 5–8 supply the holdout volumes, costs, "
        "and unit economics. All outcomes other than the retain-all baseline are closure counterfactuals on that holdout, "
        "with no policy re-selection.",
        "", "| Holdout policy | Retained definition | Eligible nights kept | Delta at 0% avoidable | Delta at 50% avoidable | Delta at 100% avoidable* |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for key, policy in result["policies"].items():
        options = {row["avoidability"]: row for row in rows if row["scenario"] == key and row["refund_treatment"] == "primary"
                   and row["recapture_case"] == "none" and row["demand_shock"] == row["variable_cost_shock"] == 0}
        definition = ", ".join(str(value) for value in policy.get("retained", []))
        if policy["type"] == "weekday":
            weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
            definition = "Close " + ", ".join(weekdays[d] for d in policy["closed_weekdays"])
        definition = definition or policy["type"]
        lines.append(f"| {key} | {definition} | {options[0]['retained_store_nights']} | "
                     + " | ".join(readout_money(options[a]["delta_vs_matched_baseline_q4"]) if a in options else "—"
                                  for a in (0, D(".5"), 1)) + " |")
    lines += [
        "", "*Columns apply only when the corresponding avoidability is configured. No recapture, no demand shock and no cost shock in this table.",
        "",
        "| Holdout policy at 50% avoidability | No recapture | Limited recapture | Higher recapture |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key in result["policies"]:
        if key == "retain_all":
            continue
        options = {row["recapture_case"]: row for row in rows if row["scenario"] == key and row["refund_treatment"] == "primary"
                   and row["avoidability"] == D(".5") and row["demand_shock"] == row["variable_cost_shock"] == 0}
        lines.append(f"| {key} | " + " | ".join(readout_money(options[case]["delta_vs_matched_baseline_q4"])
                                                 for case in ("none", "limited", "higher")) + " |")
    lines += [
        "", "Deltas include any modeled recaptured daytime contribution. Removed orders otherwise disappear from the modeled channels. Same-city night "
        "recapture requires another retained store open on that date. Zero avoidability preserves all committed fixed costs.", "",
        "## City decision matrix", "",
        "| City | Train classification | Holdout cross-check | Train contribution | Holdout contribution |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for row in result["decisions"]:
        if row["grain"] == "city":
            lines.append(f"| {row['key']} | {row['train_action']} | {row['holdout_same_rule_action']} | "
                         f"{readout_money(row['train_contribution_q4'])} | {readout_money(row['holdout_contribution_q4'])} |")
    lines += ["", "See [decision matrix](decision_matrix.csv) for the equivalent store classifications. These are screening rules that require a monitored pilot.", "",
              "## Ranked actions and monitoring", ""]
    for item in result["recommendations"]:
        lines += [
            f"### {item['rank']}. {item['recommendation']}", "",
            f"**Modeled impact.** {readout_money(item['assumed_delta_q4'])} versus the matched baseline, "
            f"resulting in {readout_money(item['modeled_result_q4'])} during the {item['scope']}.", "",
            f"**Operating change.** {item['operating_change']}", "",
            f"**Assumptions and risk.** {item['assumptions_risk']}", "",
            f"**Customer experience.** {item['customer_impact']}", "",
            f"**Success measures.** {item['success_metrics']}", "",
            f"**Monitoring period.** {item['monitoring']}", "",
        ]
        if "refund_and_stress_result_range_q4" in item:
            lo, hi = item["refund_and_stress_result_range_q4"]
            lines += [f"Across alternative refunds, pricing responses, demand and variable-cost shocks, modeled contribution ranges "
                      f"from {readout_money(lo)} to {readout_money(hi)}.", ""]
        if "delta_with_zero_avoidability_q4" in item:
            lines += [f"With zero fixed-cost avoidability and zero recapture the same policy changes contribution by "
                      f"{readout_money(item['delta_with_zero_avoidability_q4'])}. It takes "
                      f"{number(item['avoidability_to_match_baseline_pct'])}% fixed-cost avoidability to match the baseline "
                      "with zero recapture at the reference demand and cost levels.", ""]
    lines += [
        "[Scenario results](scenario_results.csv) include every tested lever level, alternative refund treatment and separate demand and cost stress. "
        "P6 whole-platform targeting deltas are separately labelled and should never be added to the night-only replay. "
        "P7 documented repeat activity but has no observation after removal of the offer.",
    ]
    return "\n".join(lines) + "\n"


def write_csv(path, rows):
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def run(root=ROOT, output=None, config_path=None):
    root = Path(root).resolve()
    output = (root / "reports" if output is None else Path(output)).resolve()
    source = root / "zippto_night_owl_v1.1"
    require(output != source and source not in output.parents, "Output overlaps original dataset")
    original = source_hashes(root)
    canonical, financial = (root / "processed" / name for name in ("night_owl.sqlite", "financial.sqlite"))
    reports = root / "reports"
    protection = (canonical, financial, root / "processed" / "questions.sqlite",
                  *(reports / file for file in ("answer_table.json", "answer_table.csv", "ANSWER_TABLE.md", "verification_results.json",
                                                "financial_reconciliation.json", "experiment_results.json", "retention_results.json", "customer_segments.csv")))
    hashes = {p.name: digest(p) for p in protection}
    config = load_config(config_path)
    margin = read_json(source / "cost_sheet.json")["gross_margin_on_goods"]
    nights, hours, day_receivers, arms = load_economics(financial, canonical)
    observed = books(nights)
    validation = validate(nights, hours, arms, reports, observed)
    city_groups, store_groups, city, store, weekly = group_rows(nights)
    hourly = hour_rows(hours)
    from_week = [row for row in weekly if row["grain"] == "overall"]
    for key, value in describe(observed).items():
        if key.endswith("_q4") or key.endswith("_paise") or key in ("orders", "store_nights"):
            require(sum(row[key] for row in from_week) == value, f"Week reconciliation differs for {key}")
    breaks = [
        {"grain": grain, "key": key, **model.break_even(books(entries), treatment, margin)}
        for grain, groups in (("overall", {"all": nights}), ("city", city_groups), ("store", store_groups))
        for key, entries in groups.items() for treatment in REFUNDS
    ]
    experiment = read_json(reports / "experiment_results.json")
    retention = read_json(reports / "retention_results.json")
    sensitivity_anchor = pricing_anchor(arms, experiment)
    training = [n for n in nights if n.day < TRAIN_END]
    holdout = [n for n in nights if n.day >= TRAIN_END]
    policies = fit_policies(training, config)
    scenarios = operation_scenarios(observed, margin, config, sensitivity_anchor["central_sensitivity_per_inr"])
    scenarios += targeted_scenarios(observed, arms, experiment, reports / "customer_segments.csv", retention, config)
    scenarios += selective_scenarios(holdout, policies, config, day_receivers)
    results = {
        "overall": {**describe(observed), **stability(nights)}, "waterfall": waterfall(observed, margin),
        "city": city, "store": store, "weekly": weekly, "hourly": hourly, "break_even": breaks,
        "policies": policies, "decisions": decision_rows(nights, config, margin), "pricing_anchor": sensitivity_anchor,
        "recommendations": recommendations(scenarios, config), "config": config, "validation": validation,
        "day_groups": {label: {**describe(books(sample)), **stability(sample)} for label, sample in
                       (("weekday", [n for n in nights if n.day.weekday() < 5]), ("weekend", [n for n in nights if n.day.weekday() >= 5]))},
        "store_night_rows": [{"city": n.city, "store_id": n.store, "ist_date": n.day.isoformat(), "week_start_ist": n.week,
                              **describe(n.book)} for n in nights],
        "top_four_gross_loss_share_pct": sum(sorted((r["share_of_loss_making_stores_gross_loss_pct"] or ZERO
                                                    for r in store if r["day_group"] == "all"), reverse=True)[:4]),
        "persistent_loss_stores": sum(row["day_group"] == "all" and row["observed_performance_pattern"] ==
                                      "persistent_weekly_losses" for row in store),
        "scenario_rows": len(scenarios), "original_sha256": original, "protected_sha256": hashes,
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p8-stage-", dir=output) as temporary:
        stage = Path(temporary)
        (stage / "PROFITABILITY_ANALYSIS.md").write_text(profitability_report(results), encoding="utf-8")
        (stage / "BREAK_EVEN_ANALYSIS.md").write_text(break_even_report(results), encoding="utf-8")
        (stage / "SCENARIO_ANALYSIS.md").write_text(scenario_report(results, scenarios), encoding="utf-8")
        (stage / "profitability_results.json").write_text(json.dumps(results, default=str, ensure_ascii=False,
                                                                    sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for name, rows in (("city_economics", city), ("store_economics", store), ("weekly_profitability", weekly),
                           ("hourly_economics", hourly), ("break_even_results", breaks), ("scenario_results", scenarios),
                           ("decision_matrix", results["decisions"])):
            write_csv(stage / f"{name}.csv", rows)
        require(original == source_hashes(root) and hashes == {p.name: digest(p) for p in protection},
                "Original inputs or verified answer artifacts changed during P8")
        for artifact in sorted(stage.iterdir()):
            artifact.replace(output / artifact.name)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Optional destination for analytical reports")
    parser.add_argument("--config", type=Path, help="Optional JSON overrides documented in SCENARIO_METHODOLOGY.md")
    args = parser.parse_args()
    started = perf_counter()
    try:
        results = run(output=args.output_dir, config_path=args.config)
    except (OSError, ValueError, ArithmeticError, KeyError) as exc:
        raise SystemExit(f"P8 stopped: {exc}") from exc
    print(f"Reconciled {results['overall']['orders']:,} night orders and {results['overall']['store_nights']} store-nights. "
          f"Generated {results['scenario_rows']:,} scenario rows in {perf_counter() - started:.2f}s.")


if __name__ == "__main__":
    main()
