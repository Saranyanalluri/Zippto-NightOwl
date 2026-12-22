"""Customer-level behavior and censoring-aware retention."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from math import exp, log, sqrt
from statistics import NormalDist, mean, median

import numpy as np

if __package__:
    from . import experiment_stats as inference
    from .run_experiment import ARMS, END, LAUNCH, START, WEEKS
else:
    import experiment_stats as inference
    from run_experiment import ARMS, END, LAUNCH, START, WEEKS


OBSERVATION_END = datetime.combine(END, time())
HORIZONS = (7, 14, 28)
DAY_SECONDS = 86400
FREQUENT_MIN = 4
MONEY_FIELDS = ("gross_gmv_paise", "refund_paise", "contribution_before_fixed_q4")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def monday(stamp):
    return stamp.date() - timedelta(days=stamp.weekday())


def seconds(delta):
    return delta.days * DAY_SECONDS + delta.seconds


@dataclass(frozen=True, slots=True)
class Order:
    order_id: str
    customer_id: str
    stamp: datetime
    is_night: bool
    gross_gmv_paise: int
    refund_paise: int
    contribution_before_fixed_q4: int
    promo: str | None
    discount_paise: int
    fee_paise: int


@dataclass(slots=True)
class History:
    arm: str
    pre_orders: int = 0
    day_orders: int = 0
    nights: list = field(default_factory=list)
    active_weeks: set = field(default_factory=set)
    night_weeks: set = field(default_factory=set)
    post_money: Counter = field(default_factory=Counter)
    night_money: Counter = field(default_factory=Counter)

    @property
    def first(self):
        return self.nights[0].stamp

    @property
    def second(self):
        return self.nights[1].stamp if len(self.nights) >= 2 else None

    @property
    def cohort_week(self):
        return monday(self.first)


def collect_histories(assignments, orders):
    histories = {}
    for customer, arm in assignments:
        require(customer not in histories and arm in ARMS, "Duplicate customer or unexpected assignment arm")
        histories[customer] = History(arm)
    order_ids = set()
    for order in orders:
        require(order.order_id not in order_ids, f"Duplicate canonical order: {order.order_id}")
        order_ids.add(order.order_id)
        require(order.customer_id in histories, f"Delivered order without assignment: {order.order_id}")
        require(START <= order.stamp.date() < END, f"Canonical timestamp outside observation window: {order.order_id}")
        require(order.is_night == (order.stamp.hour < 4), f"Night flag disagrees with IST placement: {order.order_id}")
        history = histories[order.customer_id]
        if order.stamp.date() < LAUNCH:
            history.pre_orders += 1
            continue
        week = monday(order.stamp)
        history.active_weeks.add(week)
        for name in MONEY_FIELDS:
            history.post_money[name] += getattr(order, name)
        if order.is_night:
            history.nights.append(order)
            history.night_weeks.add(week)
            for name in MONEY_FIELDS:
                history.night_money[name] += getattr(order, name)
        else:
            history.day_orders += 1
    for history in histories.values():
        history.nights.sort(key=lambda order: (order.stamp, order.order_id))
    return histories


def pre_segment(pre_orders):
    if pre_orders >= FREQUENT_MIN:
        return "previously_frequent"
    return "previously_infrequent" if pre_orders else "no_observed_pre_launch_orders"


def post_segment(history):
    if history.nights:
        return "mixed" if history.day_orders else "night_only"
    return "day_only" if history.day_orders else "no_observed_post_launch_orders"


def frequency_band(count):
    if count < 3:
        return str(count)
    if count < 5:
        return "3–4"
    return "5–9" if count < 10 else "10+"


def promotional_class(order):
    gross, discount = order.gross_gmv_paise, order.discount_paise
    require(gross > 0 and 0 <= discount <= gross and order.fee_paise >= 0, f"Invalid promotional money: {order.order_id}")
    if discount == 0:
        bracket = "0%"
    elif discount * 10 <= gross:
        bracket = "over 0% to 10%"
    elif discount * 5 <= gross:
        bracket = "over 10% to 20%"
    else:
        bracket = "over 20%"
    return (order.promo or "none_recorded", bracket, "zero_fee" if order.fee_paise == 0 else "positive_fee")


def promotion_counts(orders):
    return {
        "promo_code_orders": sum(bool(order.promo) for order in orders),
        "positive_discount_orders": sum(order.discount_paise > 0 for order in orders),
        "zero_fee_orders": sum(order.fee_paise == 0 for order in orders),
        "any_recorded_incentive_orders": sum(bool(order.promo) or order.discount_paise > 0 or order.fee_paise == 0 for order in orders),
        "discount_paise": sum(order.discount_paise for order in orders),
        "recorded_delivery_fee_paise": sum(order.fee_paise for order in orders),
    }


def horizon_status(history, days, observation_end=OBSERVATION_END):
    cutoff = history.first + timedelta(days=days)
    if cutoff >= observation_end:
        return None
    return bool(history.second is not None and history.second <= cutoff)


def horizon_metrics(buyers, days, observation_end=OBSERVATION_END):
    statuses = Counter(horizon_status(history, days, observation_end) for history in buyers)
    eligible = statuses[True] + statuses[False]
    return {"eligible_customers": eligible, "retained_customers": statuses[True] if eligible else None,
            "rate": rate(statuses[True], eligible)}


def time_summary(intervals):
    if not intervals:
        return {"count": 0, "mean_days": None, "median_days": None}
    return {"count": len(intervals), "mean_days": mean(intervals) / DAY_SECONDS,
            "median_days": median(intervals) / DAY_SECONDS}


def observed_second_times(buyers):
    return [seconds(history.second - history.first) for history in buyers if history.second is not None]


def cohort_rows(buyers, observation_end=OBSERVATION_END):
    cohorts = defaultdict(list)
    for history in buyers:
        for arm in ("all", history.arm):
            cohorts[(arm, history.cohort_week)].append(history)
    rows = []
    for (arm, cohort), people in sorted(cohorts.items()):
        group = {"arm": arm, "cohort_week_start_ist": cohort.isoformat(), "cohort_size": len(people)}
        for offset in range(1, 8):
            week = cohort + timedelta(weeks=offset)
            observable = week + timedelta(weeks=1) <= observation_end.date()
            retained = sum(week in history.night_weeks for history in people) if observable else None
            rows.append({**group, "metric": "calendar_week_retention", "week_offset": offset,
                         "activity_week_start_ist": week.isoformat(), "observable": observable,
                         "eligible_customers": len(people) if observable else 0, "retained_customers": retained,
                         "rate": rate(retained, len(people)) if observable else None})
        for horizon in HORIZONS:
            summary = horizon_metrics(people, horizon, observation_end)
            rows.append({**group, "metric": "fixed_horizon_repeat", "horizon_days": horizon,
                         "observable": summary["eligible_customers"] > 0, **summary})
        durations = time_summary(observed_second_times(people))
        rows.append({**group, "metric": "observed_time_to_second", "observed_second_orders": durations["count"],
                     "mean_days_to_second": durations["mean_days"], "median_days_to_second": durations["median_days"]})
    return rows


def aggregate_calendar_retention(cohorts):
    rows = []
    for offset in range(1, 8):
        usable = [row for row in cohorts if row["arm"] == "all" and row["metric"] == "calendar_week_retention"
                  and row["week_offset"] == offset and row["observable"]]
        eligible = sum(row["eligible_customers"] for row in usable)
        retained = sum(row["retained_customers"] for row in usable)
        rows.append({"week_offset": offset, "eligible_customers": eligible,
                     "retained_customers": retained if eligible else None, "rate": rate(retained, eligible)})
    return rows


def follow_up(history, observation_end):
    event = history.second is not None
    end = history.second if event else observation_end
    require(history.first <= end and history.first < observation_end and (not event or end < observation_end),
            "Invalid second-order event or censoring time")
    return seconds(end - history.first), event


def kaplan_meier(buyers, observation_end=OBSERVATION_END):
    """Product-limit estimator with Greenwood log-log pointwise intervals."""
    totals = defaultdict(Counter)
    for history in buyers:
        elapsed, event = follow_up(history, observation_end)
        totals[elapsed][event] += 1
    at_risk = len(buyers)
    survival = 1.0
    greenwood = 0.0
    curve = []
    z = NormalDist().inv_cdf(.975)
    median_elapsed = None
    for elapsed, counts in sorted(totals.items()):
        events, censored = counts[True], counts[False]
        if events:
            survival *= (at_risk - events) / at_risk
            if at_risk > events:
                greenwood += events / (at_risk * (at_risk - events))
        if 0 < survival < 1:
            transformed = log(-log(survival))
            delta = z * sqrt(greenwood) / abs(log(survival))
            lower = 1 - exp(-exp(transformed - delta))
            upper = 1 - exp(-exp(transformed + delta))
        else:
            lower = upper = 1 - survival
        curve.append({"elapsed_seconds": elapsed, "at_risk": at_risk, "second_orders": events,
                      "censored": censored, "cumulative_repeat": 1 - survival, "ci_lower": lower, "ci_upper": upper})
        if survival <= .5 and median_elapsed is None:
            median_elapsed = elapsed
        at_risk -= events + censored
    horizons = {}
    for days in HORIZONS:
        target = days * DAY_SECONDS
        observed = [row for row in curve if row["elapsed_seconds"] <= target]
        supported = bool(curve and target <= curve[-1]["elapsed_seconds"])
        if supported and observed:
            selected = observed[-1]
            horizons[str(days)] = {name: selected[name] for name in ("cumulative_repeat", "ci_lower", "ci_upper")}
        elif supported:
            horizons[str(days)] = {"cumulative_repeat": 0.0, "ci_lower": 0.0, "ci_upper": 0.0}
        else:
            horizons[str(days)] = None
    return {"observed_second_orders": sum(row["second_orders"] for row in curve),
            "right_censored": sum(row["censored"] for row in curve), "median_elapsed_seconds": median_elapsed,
            "horizons": horizons, "curve": curve}


def weekly_metrics(histories):
    rows = []
    for arm in ("all", *ARMS):
        group = [history for history in histories.values() if arm == "all" or history.arm == arm]
        by_week = defaultdict(list)
        for history in group:
            for order in history.nights:
                by_week[monday(order.stamp)].append(order)
        for number, week in enumerate(WEEKS, 1):
            orders = by_week[week]
            active_night = sum(week in history.night_weeks for history in group)
            new_night = sum(bool(history.nights) and week == history.cohort_week for history in group)
            rows.append({"arm": arm, "week_since_launch": number, "week_start_ist": week.isoformat(),
                         "assigned_users": len(group), "active_any_customers": sum(week in history.active_weeks for history in group),
                         "active_night_customers": active_night, "new_night_customers": new_night,
                         "returning_night_customers": active_night - new_night, "night_orders": len(orders),
                         **promotion_counts(orders)})
    return rows


def promotion_breakdown(buyers):
    cells = defaultdict(Counter)
    stages = defaultdict(list)
    for history in buyers:
        for index, order in enumerate(history.nights):
            stage = "first" if index == 0 else "subsequent"
            promo, discount, fee = promotional_class(order)
            cell = cells[history.arm, frequency_band(len(history.nights)), stage, promo, discount, fee]
            cell["night_orders"] += 1
            cell["gross_gmv_paise"] += order.gross_gmv_paise
            cell["discount_paise"] += order.discount_paise
            stages["all", stage].append(order)
            stages[history.arm, stage].append(order)
    keys = ("arm", "night_order_frequency_band", "sequence_stage", "promo_code", "discount_bracket", "recorded_fee_status")
    detail = [{**dict(zip(keys, key)), **value} for key, value in sorted(cells.items())]
    stage_totals = [
        {"arm": arm, "sequence_stage": stage, "night_orders": len(orders), **promotion_counts(orders)}
        for (arm, stage), orders in sorted(stages.items())
    ]
    return {"segments": detail, "stage_totals": stage_totals}


def pre_behaviour(histories):
    counts = defaultdict(Counter)
    for history in histories.values():
        group = counts[pre_segment(history.pre_orders)]
        group["assigned_users"] += 1
        group["pre_launch_orders"] += history.pre_orders
        group["post_launch_orders"] += history.day_orders + len(history.nights)
        group["night_customers"] += bool(history.nights)
        group["repeat_night_customers"] += len(history.nights) >= 2
        group["post_launch_night_orders"] += len(history.nights)
    repeat_total = sum(group["repeat_night_customers"] for group in counts.values())
    return [
        {"pre_segment": name, **counts[name],
         "night_adoption_rate": rate(counts[name]["night_customers"], counts[name]["assigned_users"]),
         "assigned_night_repeat_rate": rate(counts[name]["repeat_night_customers"], counts[name]["assigned_users"]),
         "buyer_repeat_rate": rate(counts[name]["repeat_night_customers"], counts[name]["night_customers"]),
         "share_of_repeat_night_customers": rate(counts[name]["repeat_night_customers"], repeat_total)}
        for name in ("no_observed_pre_launch_orders", "previously_infrequent", "previously_frequent")
    ]


def experiment_retention(histories):
    treated = np.array([history.arm == ARMS[0] for history in histories.values()])
    people = list(histories.values())
    final_weeks = set(WEEKS[-2:])
    outcomes = {
        "at_least_two_night_orders": [len(h.nights) >= 2 for h in people],
        "night_orders_in_multiple_weeks": [len(h.night_weeks) >= 2 for h in people],
        "any_night_order_final_two_weeks": [bool(final_weeks & h.night_weeks) for h in people],
        "total_active_purchasing_weeks": [len(h.active_weeks) for h in people],
    }
    rows = []
    for label, values in outcomes.items():
        values = np.asarray(values, dtype=int)
        t, c = values[treated], values[~treated]
        rows.append({"scope": "assigned_itt", "metric": label, "treatment_numerator": int(t.sum()),
                     "control_numerator": int(c.sum()), **inference.difference(t, c)})
    for row, adjusted in zip(rows, inference.holm([row["p_value"] for row in rows])):
        row["holm_p_value"] = adjusted
    groups = [[h for h in people if h.nights and h.arm == arm] for arm in ARMS]
    conditional = {
        "at_least_two_night_orders": [horizonless(people, lambda h: len(h.nights) >= 2) for people in groups],
        "night_orders_in_multiple_weeks": [horizonless(people, lambda h: len(h.night_weeks) >= 2) for people in groups],
        "any_night_order_final_two_weeks": [horizonless(people, lambda h: bool(final_weeks & h.night_weeks)) for people in groups],
        **{f"repeat_within_{days}d": [horizon_metrics(people, days) for people in groups] for days in HORIZONS},
    }
    for metric, (t, c) in conditional.items():
        rows.append({"scope": "observed_night_buyers_descriptive", "metric": metric,
                     "treatment_n": t["eligible_customers"], "control_n": c["eligible_customers"],
                     "treatment_numerator": t["retained_customers"], "control_numerator": c["retained_customers"],
                     "treatment_mean": t["rate"], "control_mean": c["rate"]})
    return rows


def horizonless(buyers, indicator):
    count = sum(indicator(history) for history in buyers)
    return {"eligible_customers": len(buyers), "retained_customers": count, "rate": rate(count, len(buyers))}


def customer_row(uid, history):
    follow_seconds, event = follow_up(history, OBSERVATION_END) if history.nights else (None, None)
    return {
        "customer_id": uid, "experiment_arm": history.arm, "pre_segment": pre_segment(history.pre_orders),
        "pre_launch_orders": history.pre_orders, "post_segment": post_segment(history),
        "post_launch_day_orders": history.day_orders, "post_launch_night_orders": len(history.nights),
        "night_order_frequency_band": frequency_band(len(history.nights)), "post_launch_active_weeks": len(history.active_weeks),
        "post_launch_night_active_weeks": len(history.night_weeks),
        "first_night_ist": history.first.isoformat(sep=" ") if history.nights else None,
        "second_night_ist": history.second.isoformat(sep=" ") if history.second else None,
        "cohort_week_start_ist": history.cohort_week.isoformat() if history.nights else None,
        "time_to_second_or_censor_seconds": follow_seconds, "second_night_order_observed": event,
        **{f"repeat_within_{days}d": horizon_status(history, days) if history.nights else None for days in HORIZONS},
        **{f"post_{name}": history.post_money[name] for name in MONEY_FIELDS},
        **{f"night_{name}": history.night_money[name] for name in MONEY_FIELDS},
        **{f"night_{name}": value for name, value in promotion_counts(history.nights).items()},
    }


def analyze(histories):
    buyers = [history for history in histories.values() if history.nights]
    require(bool(buyers), "Retention analysis requires observed night buyers")
    cohorts = cohort_rows(buyers)
    frequency = Counter(len(history.nights) for history in buyers)
    bands = Counter(frequency_band(len(history.nights)) for history in buyers)
    post_segments = Counter(post_segment(history) for history in histories.values())
    repeaters = len(buyers) - frequency[1]
    elapsed = [seconds(second.stamp - first.stamp)
               for history in buyers for first, second in zip(history.nights, history.nights[1:])]
    second_times = observed_second_times(buyers)
    return {
        "assigned_users": len(histories),
        "behaviour": {
            "unique_night_customers": len(buyers), "night_orders": sum(len(history.nights) for history in buyers),
            "one_time_night_customers": frequency[1], "repeat_night_customers": repeaters,
            "repeat_rate_q8": rate(repeaters, len(buyers)),
            "night_orders_per_customer": [{"night_orders": key, "customers": value} for key, value in sorted(frequency.items())],
            "night_order_frequency_bands": {key: bands[key] for key in ("1", "2", "3–4", "5–9", "10+")},
            "median_night_orders": median(len(history.nights) for history in buyers),
            "mean_night_orders": mean(len(history.nights) for history in buyers),
            "consecutive_night_gaps": time_summary(elapsed), "observed_time_to_second": time_summary(second_times),
            "post_launch_customer_mix": {label: post_segments[label] for label in ("night_only", "day_only", "mixed", "no_observed_post_launch_orders")},
            "multiple_night_week_customers": sum(len(history.night_weeks) >= 2 for history in buyers),
            "night_financials": {name: sum(history.night_money[name] for history in buyers) for name in MONEY_FIELDS},
        },
        "retention": {
            "fixed_horizons": {str(days): horizon_metrics(buyers, days) for days in HORIZONS},
            "calendar_retention": aggregate_calendar_retention(cohorts), "cohorts": cohorts,
            "kaplan_meier": kaplan_meier(buyers),
        },
        "weekly": weekly_metrics(histories), "experiment": experiment_retention(histories),
        "promotions": promotion_breakdown(buyers), "pre_launch_behaviour": pre_behaviour(histories),
    }
