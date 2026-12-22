"""P6 intention-to-treat experiment analysis using canonical P2 and P3 data."""

import argparse
import csv
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

if __package__:
    from . import experiment_stats as inference
    from .verify_answers import ROOT, source_hashes
else:
    import experiment_stats as inference
    from verify_answers import ROOT, source_hashes


LAUNCH = date(2026, 9, 28)
START = date(2026, 8, 3)
END = date(2026, 11, 23)
WEEKS = tuple(LAUNCH + timedelta(weeks=index) for index in range((END - LAUNCH).days // 7))
ARMS = ("free_delivery", "control")
SCENARIOS = ("primary", "goods_margin_refund", "platform_funded_refund", "goods_margin_refund_as_of_end")
PRIMARY = "night_orders"
MONEY = {
    "gross_gmv": ("gmv_paise", 100), "net_gmv": ("net_gmv_paise", 100),
    "discounts": ("discount_paise", 100), "delivery_fees": ("delivery_fee_paise", 100),
    "refunds": ("refunded_gmv_paise", 100), "variable_costs": ("variable_cost_paise", 100),
    **{f"{scenario}_{measure}": (f"{scenario}_{column}_q4", 10000)
       for scenario in SCENARIOS
       for measure, column in (("net_revenue", "net_revenue"), ("contribution", "contribution_before_fixed"))},
}
WEEKLY_COLUMNS = ("night_orders", "day_orders", "total_orders", "night_gross_gmv", "paid_night_orders", "free_night_orders", *MONEY)
SECONDARY = (
    "night_conversion", "night_repeat_probability", "day_orders", "total_orders", "gross_gmv", "net_gmv",
    "discounts", "delivery_fees", "refunds", "primary_net_revenue", "variable_costs", "primary_contribution",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_only(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


@dataclass
class Cohort:
    users: tuple
    treatment: np.ndarray
    cities: np.ndarray
    signup_age: np.ndarray
    pre: dict
    post: dict
    weekly_night: np.ndarray
    assignment_date_counts: dict


def aggregate_users(customer_rows, assignments, weekly_rows):
    """Build arrays from the assignment frame, retaining assigned zero-order users."""
    customers = {uid: (city, signed) for uid, city, signed in customer_rows}
    groups = {uid: (arm, assigned_at) for uid, arm, assigned_at in assignments}
    require(len(groups) == len(assignments) and len(customers) == len(customer_rows), "Duplicate customer or assignment ID")
    require(customers.keys() == groups.keys(), "Assignment and customer coverage differ")
    require({arm for arm, _ in groups.values()} == set(ARMS), "Unexpected or missing experiment arm")
    dates = Counter(assigned for _, assigned in groups.values())
    require(dates == {LAUNCH.isoformat(): len(groups)}, "Assignment dates differ from the documented launch date")
    users = tuple(sorted(groups))
    position = {uid: index for index, uid in enumerate(users)}
    treatment = np.array([groups[uid][0] == ARMS[0] for uid in users])
    cities = np.array([customers[uid][0] for uid in users])
    age = np.array([(LAUNCH - date.fromisoformat(customers[uid][1])).days for uid in users], dtype=np.int64)
    require(np.all(age > 0), "Customer signup must precede launch for the pre-treatment customer frame")
    require(np.all(cities != "") and all(customers[uid][0] is not None for uid in users), "Missing customer city")
    pre = {name: np.zeros(len(users), dtype=np.int64) for name in WEEKLY_COLUMNS}
    post = {name: np.zeros(len(users), dtype=np.int64) for name in WEEKLY_COLUMNS}
    weekly = np.zeros((len(users), len(WEEKS)), dtype=np.int64)
    seen = set()
    for uid, week_text, *values in weekly_rows:
        require(uid in position, "Qualifying order belongs to a customer without an assignment")
        week = date.fromisoformat(week_text)
        require(START <= week < END and week.weekday() == 0, "Invalid canonical order week")
        require((uid, week) not in seen and len(values) == len(WEEKLY_COLUMNS), "Weekly order aggregation has duplicate or malformed rows")
        seen.add((uid, week))
        i = position[uid]
        period = pre if week < LAUNCH else post
        for column, value in zip(WEEKLY_COLUMNS, values):
            period[column][i] += value
        if week >= LAUNCH:
            weekly[i, (week - LAUNCH).days // 7] = values[0]
    for period in (pre, post):
        require(np.array_equal(period["night_orders"] + period["day_orders"], period["total_orders"]),
                "Day and night orders do not reconcile to all orders")
        require(np.array_equal(period["paid_night_orders"] + period["free_night_orders"], period["night_orders"]),
                "Night order fees do not reconcile")
        for scenario in SCENARIOS:
            expected = period[f"{scenario}_net_revenue"] - period["variable_costs"] * 100
            require(np.array_equal(expected, period[f"{scenario}_contribution"]), "P3 contribution does not reconcile before fixed costs")
    require(np.array_equal(weekly.sum(axis=1), post["night_orders"]), "Weekly outcomes do not reconcile")
    return Cohort(users, treatment, cities, age, pre, post, weekly, dict(dates))


def load_cohort(canonical, financial):
    with read_only(canonical) as db:
        customers = db.execute("SELECT customer_id, city, signup_date FROM customers").fetchall()
        assignments = db.execute("SELECT customer_id, experiment_group, assigned_at FROM experiment_assignments").fetchall()
        order_count = db.execute("SELECT COUNT(*) FROM delivered_orders").fetchone()[0]
    money = ", ".join(f"SUM({column})" for column, _ in MONEY.values())
    with read_only(financial) as db:
        weekly_rows = db.execute(f"""
            SELECT customer_id, week_start_ist, COUNT(*) FILTER (WHERE is_night = 1),
                   COUNT(*) FILTER (WHERE is_night = 0), COUNT(*),
                   SUM(CASE WHEN is_night = 1 THEN gmv_paise ELSE 0 END),
                   COUNT(*) FILTER (WHERE is_night = 1 AND delivery_fee_paise > 0),
                   COUNT(*) FILTER (WHERE is_night = 1 AND delivery_fee_paise = 0),
                   {money}
            FROM order_financials GROUP BY customer_id, week_start_ist
        """)
        cohort = aggregate_users(customers, assignments, weekly_rows)
        fixed = db.execute("SELECT SUM(fixed_cost_paise), COUNT(*) FROM store_night_financial_ledger").fetchone()
    require(int(cohort.pre["total_orders"].sum() + cohort.post["total_orders"].sum()) == order_count,
            "Experiment orders differ from the validated P2 population")
    return cohort, {"fixed_cost_paise": fixed[0], "eligible_store_nights": fixed[1], "allocated_to_arms": False}


def verify_q12(result, primary, p4, p5):
    published = {row["label"]: row for row in next(row for row in p4["questions"] if row["number"] == 12)["results"]}
    verified = {row["label"]: row for row in p5["reference"]["answers"]["12"]}
    treatment_rate = Fraction(result[ARMS[0]]["night_orders"], primary["treatment_n"])
    control_rate = Fraction(result[ARMS[1]]["night_orders"], primary["control_n"])
    for reports in (published, verified):
        for arm in ARMS:
            require((reports[arm]["numerator"], reports[arm]["denominator"]) ==
                    (result[arm]["night_orders"], result[arm]["assigned_users"]), f"Q12 counts disagree for {arm}")
        lift = reports["relative lift"]
        require(control_rate > 0 and Fraction(lift["numerator"], lift["denominator"]) ==
                (treatment_rate - control_rate) / control_rate, "Relative lift differs from verified Q12")


def scaled(effect, size):
    return {name: effect[name] * size for name in ("effect", "ci_lower", "ci_upper")}


def scale_for(metric):
    return MONEY.get(metric, (None, 1))[1]


def arrays(cohort, metric):
    if metric == "night_conversion":
        values = cohort.post[PRIMARY] > 0
    elif metric == "night_repeat_probability":
        values = cohort.post[PRIMARY] >= 2
    else:
        values = cohort.post[metric]
        if scale_for(metric) != 1:
            values = values / scale_for(metric)
    return values[cohort.treatment], values[~cohort.treatment]


def integrity(cohort):
    observed = {}
    for arm, mask in zip(ARMS, (cohort.treatment, ~cohort.treatment)):
        values = cohort.post[PRIMARY][mask]
        observed[arm] = {
            "assigned_users": int(mask.sum()), "night_orders": int(values.sum()),
            "zero_night_order_users": int((values == 0).sum()),
            "zero_any_post_launch_order_users": int((cohort.post["total_orders"][mask] == 0).sum()),
            "night_orders_with_recorded_fee": int(cohort.post["paid_night_orders"][mask].sum()),
            "night_orders_with_zero_fee": int(cohort.post["free_night_orders"][mask].sum()),
        }
    return {
        "arms": observed, "assignment_dates": cohort.assignment_date_counts, "unique_assignment_and_customer_coverage": True,
        "recorded_night_fee_mismatches": {
            "treatment_positive_fee": observed[ARMS[0]]["night_orders_with_recorded_fee"],
            "control_zero_fee": observed[ARMS[1]]["night_orders_with_zero_fee"],
        },
        "documented_randomization_ratio": None, "assignment_probability_source": "No ratio specified in supplied official requirements or assignment data",
        "srm_assumption": "Diagnostic only under a hypothetical 1:1 user allocation",
        "conditional_equal_split_srm": inference.sample_ratio_mismatch(*(observed[arm]["assigned_users"] for arm in ARMS), 0.5),
        "exposure_log_available": False,
    }


def balance(cohort):
    variables = {
        "signup_age_days": cohort.signup_age,
        **{f"customer_city_{city}": cohort.cities == city for city in sorted(set(cohort.cities))},
        "pre_any_order": cohort.pre["total_orders"] > 0, "pre_day_orders": cohort.pre["day_orders"],
        "pre_night_orders": cohort.pre["night_orders"], "pre_total_orders": cohort.pre["total_orders"],
        "pre_gross_gmv_inr": cohort.pre["gross_gmv"] / 100,
    }
    return [
        {"covariate": name, **inference.standardized_difference(values[cohort.treatment], values[~cohort.treatment])}
        for name, values in variables.items()
    ]


def make_economics(cohort, metric_results, primary):
    metrics = metric_results
    nt = primary["treatment_n"]
    for scenario in SCENARIOS[1:]:
        for name in (f"{scenario}_net_revenue", f"{scenario}_contribution"):
            metrics[name] = inference.difference(*arrays(cohort, name))
    main = [PRIMARY, "day_orders", "total_orders", "gross_gmv", "net_gmv", "delivery_fees", "variable_costs",
            "primary_net_revenue", "primary_contribution"]
    rows = [
        {"kind": "incremental", "metric": name, "unit": "orders" if name in (PRIMARY, "day_orders", "total_orders") else "INR",
         "per_assigned_user_effect": metrics[name]["effect"], "per_assigned_user_ci_lower": metrics[name]["ci_lower"],
         "per_assigned_user_ci_upper": metrics[name]["ci_upper"],
         **{f"scaled_{key}": value for key, value in scaled(metrics[name], nt).items()}}
        for name in main + [f"{s}_{m}" for s in SCENARIOS[1:] for m in ("net_revenue", "contribution")]
    ]
    night_t, night_c = arrays(cohort, PRIMARY)
    cost_t, cost_c = arrays(cohort, "variable_costs")
    fee_t, fee_c = arrays(cohort, "delivery_fees")
    definitions = [
        ("variable_cost_per_incremental_night_order", cost_t, cost_c),
        ("recorded_fee_shortfall_per_incremental_night_order", -fee_t, -fee_c),
        ("variable_cost_plus_fee_shortfall_per_incremental_night_order", cost_t - fee_t, cost_c - fee_c),
        ("primary_contribution_per_incremental_night_order", *arrays(cohort, "primary_contribution")),
    ]
    for name, t, c in definitions:
        rows.append({"kind": "ratio", "metric": name, "unit": "INR/incremental night order",
                     **inference.ratio_of_effects(t, c, night_t, night_c, primary)})
    require(np.isclose(metrics[PRIMARY]["effect"] + metrics["day_orders"]["effect"], metrics["total_orders"]["effect"], atol=1e-12),
            "Cannibalization components do not add")
    for scenario in SCENARIOS:
        require(np.isclose(metrics[f"{scenario}_net_revenue"]["effect"] - metrics["variable_costs"]["effect"],
                           metrics[f"{scenario}_contribution"]["effect"], atol=1e-9), "Incremental economics do not reconcile")
    return rows


def exploratory(cohort):
    t, c = cohort.treatment, ~cohort.treatment
    cities = []
    for city in sorted(set(cohort.cities)):
        mask = cohort.cities == city
        nt, nc = int((t & mask).sum()), int((c & mask).sum())
        if min(nt, nc) >= 2:
            effect = inference.difference(cohort.post[PRIMARY][t & mask], cohort.post[PRIMARY][c & mask])
        else:
            effect = {"treatment_n": nt, "control_n": nc, "effect": None, "p_value": None}
        cities.append({"city": str(city), **effect})
    weekly = [{"week_since_launch": index + 1, "week_start_ist": day.isoformat(),
               **inference.difference(cohort.weekly_night[t, index], cohort.weekly_night[c, index])}
              for index, day in enumerate(WEEKS)]
    late_minus_early = cohort.weekly_night[:, -2:].mean(axis=1) - cohort.weekly_night[:, :2].mean(axis=1)
    novelty = inference.difference(late_minus_early[t], late_minus_early[c])
    x = cohort.pre["total_orders"]
    checks = {metric: inference.cuped(*arrays(cohort, metric), x[t], x[c])
              for metric in (PRIMARY, "day_orders", "total_orders", "gross_gmv", "primary_contribution")}
    gross_t, gross_c = cohort.post["night_gross_gmv"][t] / 100, cohort.post["night_gross_gmv"][c] / 100
    aov = inference.ratio_of_totals(gross_t, gross_c, *arrays(cohort, PRIMARY))
    return {"customer_city": cities, "weekly_night_orders": weekly, "late_minus_early_weekly_night_effect": novelty,
            "cuped_pre_total_orders": checks, "night_gross_aov_ratio_of_totals": aov}


def analyze(cohort, fixed, p4, p5):
    compliance = integrity(cohort)
    t, c = arrays(cohort, PRIMARY)
    primary = inference.difference(t, c)
    primary["relative_lift"] = inference.relative_lift(primary)
    verify_q12(compliance["arms"], primary, p4, p5)
    reference = inference.independent_welch(t, c)
    require(np.allclose(
        [primary["effect"], primary["standard_error"], primary["df"], primary["ci_lower"], primary["ci_upper"], primary["p_value"],
         primary["relative_lift"]["ci_lower_percent"], primary["relative_lift"]["ci_upper_percent"]],
        [reference["effect"], reference["standard_error"], reference["df"], *reference["ci_95"], reference["p_value"],
         *reference["relative_ci_95_percent"]], rtol=1e-8, atol=1e-12,
    ), "Independent Welch and log-ratio checks disagree")
    bootstrap = inference.bootstrap_night_orders(t, c)
    primary["incremental_treatment_population"] = scaled(primary, primary["treatment_n"])
    primary["bootstrap"] = bootstrap
    primary["independent_reference"] = reference
    primary["exact_q12_reconciliation"] = True
    secondary = {name: inference.difference(*arrays(cohort, name)) for name in SECONDARY}
    for name, result in secondary.items():
        require(inference.check_secondary_welch(*arrays(cohort, name), result),
                f"Independent secondary Welch check disagrees for {name}")
    adjusted = inference.holm([value["p_value"] for value in secondary.values()])
    for result, p in zip(secondary.values(), adjusted):
        result["holm_p_value"] = p
    economics = make_economics(cohort, {PRIMARY: primary, **secondary}, primary)
    return {"integrity": compliance, "primary": primary, "secondary": secondary,
            "independent_secondary_welch_checks": len(secondary), "balance": balance(cohort),
            "exploratory": exploratory(cohort), "economics": economics, "shared_night_overhead": fixed}


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def bounds(row, digits=4, factor=1):
    return f"[{factor * row['ci_lower']:,.{digits}f}, {factor * row['ci_upper']:,.{digits}f}]"


def metric_unit(name):
    if name in ("night_conversion", "night_repeat_probability"):
        return "probability"
    return "INR/assigned user" if name in MONEY else "orders/assigned user"


def report(results):
    p = results["primary"]
    r = p["relative_lift"]
    bs = p["bootstrap"]
    integrity = results["integrity"]
    srm = integrity["conditional_equal_split_srm"]
    arms = integrity["arms"]
    fixed = results["shared_night_overhead"]
    lines = [
        "# P6 experiment readout",
        "",
        "Assignment-based intention-to-treat over 28 September through 22 November 2026 IST. "
        "The primary endpoint is delivered night orders per assigned user. "
        "See [experiment methodology](../docs/EXPERIMENT_METHODOLOGY.md) for estimands, precision, units and limitations.",
        "", "## Assignment integrity and baseline balance", "",
        "| Arm | Assigned | Night orders | Zero night orders (users) | Zero post-launch orders (users) | Night orders with recorded fee | Night orders with zero fee |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, row in arms.items():
        lines.append(f"| {name} | {row['assigned_users']:,} | {row['night_orders']:,} | {row['zero_night_order_users']:,} | "
                     f"{row['zero_any_post_launch_order_users']:,} | {row['night_orders_with_recorded_fee']:,} | {row['night_orders_with_zero_fee']:,} |")
    highest = max((item for item in results["balance"] if item["smd"] is not None), key=lambda item: abs(item["smd"]))
    lines += [
        "",
        "Assignment and customer keys are unique and cover the same population. The recorded assignment date is 28 September 2026 for every user. "
        "Fee checks cover observed deliveries. User exposure and the allocation mechanism are unavailable.",
        "",
        f"The supplied materials give no allocation ratio. Under an explicitly hypothetical 50:50 split, "
        f"Pearson χ²(1) = {srm['chi_square']:.4f}, p = {srm['p_value']:.4f} "
        f"(exact binomial p = {srm['exact_binomial_p_value']:.4f}). This diagnostic cannot validate the assignment mechanism. "
        f"The largest absolute pre-treatment standardized mean difference was {abs(highest['smd']):.4f} "
        f"({highest['covariate']}). See [baseline balance](experiment_balance.csv) for all checked covariates.",
        "", "## Primary endpoint", "",
        "| Arm | Mean night orders per assigned user | User-level sample variance |", "| --- | ---: | ---: |",
        f"| Free delivery | {p['treatment_mean']:.6f} | {p['treatment_variance']:.6f} |",
        f"| Control | {p['control_mean']:.6f} | {p['control_variance']:.6f} |",
        "",
        f"Welch difference **{p['effect']:+.5f}** orders per user (SE {p['standard_error']:.5f}, 95% CI {bounds(p, 5)}, "
        f"two-sided p = {p['p_value']:.6g}). Relative lift **{r['percent']:.2f}%** "
        f"(95% log-ratio delta CI [{r['ci_lower_percent']:.2f}%, {r['ci_upper_percent']:.2f}%]). "
        f"The treatment-population estimate is **{p['incremental_treatment_population']['effect']:+,.1f}** night orders "
        f"(95% CI {bounds(p['incremental_treatment_population'], 1)}), conditional on the assignment assumptions. Counts and exact lift match Q12.",
        "",
        f"The user-level bootstrap used {bs['replicates']:,} replicates with seed {bs['seed']} and batches of {bs['batch_size']}. "
        f"Percentile 95% CI for the difference was [{bs['absolute_ci_95'][0]:.5f}, {bs['absolute_ci_95'][1]:.5f}] "
        f"and for lift [{bs['relative_ci_95_percent'][0]:.2f}%, {bs['relative_ci_95_percent'][1]:.2f}%]. "
        "A separate SciPy test and standard-library moment calculations agreed with the primary analytic result.",
        "", "## Secondary outcomes", "",
        "Welch 95% intervals are pointwise. Holm p-values adjust the 12 secondary tests as one family. "
        "The separate SciPy test API verified all 12 intervals and p-values. "
        "Conversion and repeat effects below are percentage points. Financial and frequency measures use the full assigned population.",
        "", "| Measure | Free delivery mean | Control mean | Effect | 95% CI | Holm p |", "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, row in results["secondary"].items():
        prob = metric_unit(name) == "probability"
        factor = 100 if prob else 1
        label = name.replace("_", " ") + (" (pp)" if prob else f" ({metric_unit(name)})")
        p_value = "—" if row["holm_p_value"] is None else f"{row['holm_p_value']:.4g}"
        means = [f"{row[key] * factor:,.4f}" + ("%" if prob else "") for key in ("treatment_mean", "control_mean")]
        lines.append(f"| {label} | {means[0]} | {means[1]} | {row['effect'] * factor:+,.4f} | {bounds(row, factor=factor)} | {p_value} |")
    economics = {row["metric"]: row for row in results["economics"]}
    lines += [
        "", "## Cannibalization and incremental economics", "",
        "Effects below are per-user differences multiplied by the actual free-delivery assignment count. "
        "Night plus day increments equal total increments. The day contrast assesses aggregate displacement and cannot track substitution by an individual order.",
        "", "| Outcome | Treatment-population increment | Pointwise 95% CI |",
        "| --- | ---: | ---: |",
    ]
    for name in (PRIMARY, "day_orders", "total_orders", "gross_gmv", "net_gmv", "delivery_fees", "variable_costs",
                 "primary_net_revenue", "primary_contribution", *(f"{scenario}_contribution" for scenario in SCENARIOS[1:])):
        row = economics[name]
        prefix = "₹" if row["unit"] == "INR" else ""
        lines.append(f"| {name.replace('_', ' ')} | {prefix}{row['scaled_effect']:+,.2f} | "
                     f"[{row['scaled_ci_lower']:,.2f}, {row['scaled_ci_upper']:,.2f}] |")
    day = economics["day_orders"]
    total = economics["total_orders"]
    if total["scaled_ci_lower"] > 0 and day["scaled_ci_lower"] < 0 < day["scaled_ci_upper"]:
        lines += ["", "The total-order interval is positive. The day-order interval spans a decline and an increase, "
                  "so the data allow some aggregate daytime displacement even with higher total volume."]
    lines += ["", "| Cost or contribution ratio | INR per incremental night order | Delta 95% CI |", "| --- | ---: | ---: |"]
    for name, row in economics.items():
        if row["kind"] != "ratio":
            continue
        if row["estimate"] is None:
            lines.append(f"| {name.replace('_', ' ')} | Withheld | {row['reason']} |")
        else:
            lines.append(f"| {name.replace('_', ' ')} | {row['estimate']:+,.2f} | {bounds(row, 2)} |")
    include_zero = lambda v: v["scaled_ci_lower"] <= 0 <= v["scaled_ci_upper"]
    signs = {np.sign(economics[f"{scenario}_contribution"]["scaled_effect"]) for scenario in SCENARIOS}
    inconclusive = sum(include_zero(economics[f"{scenario}_contribution"]) for scenario in SCENARIOS)
    signs_description = "The estimated contribution sign is unchanged across refund scenarios." if len(signs) == 1 else "The estimated contribution sign changes across refund scenarios."
    lines += [
        "",
        f"{signs_description} The pointwise interval includes zero under {inconclusive} of {len(SCENARIOS)} scenarios. "
        f"The primary contribution endpoint has a Holm-adjusted secondary p-value of "
        f"{results['secondary']['primary_contribution']['holm_p_value']:.4f}. "
        "The combined cost ratio is incremental variable cost plus the shortfall in recorded fees, divided by incremental night orders. "
        "The fee shortfall can reflect volume and mix as well as pricing. Net contribution already includes recorded fees.",
        "",
        f"Shared night-store overhead was ₹{fixed['fixed_cost_paise'] / 100:,.2f} for {fixed['eligible_store_nights']:,} store-nights. "
        "It stays outside arm comparisons. The experiment estimates the free-delivery policy under existing operations. "
        "It does not estimate the economics of opening or closing the night service.",
        "", "## Exploratory checks", "",
        "Customer city is taken from the customer table for the assigned pre-launch signup population and assumes that its unversioned city is static. "
        "City intervals are pointwise and do not establish differences in response between cities.",
        "", "| Customer city | Free delivery n | Control n | Night order effect per user | 95% CI |", "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in results["exploratory"]["customer_city"]:
        lines.append(f"| {row['city']} | {row['treatment_n']:,} | {row['control_n']:,} | {row['effect']:+.5f} | {bounds(row, 5)} |")
    weekly = results["exploratory"]["weekly_night_orders"]
    contrast = results["exploratory"]["late_minus_early_weekly_night_effect"]
    aov = results["exploratory"]["night_gross_aov_ratio_of_totals"]
    lines += [
        "", f"Weekly assignment-based night-order effects ranged from {min(row['effect'] for row in weekly):+.5f} "
        f"to {max(row['effect'] for row in weekly):+.5f} orders per user. The late-minus-early contrast "
        f"(weeks 7–8 versus 1–2) was {contrast['effect']:+.5f} per user per week (95% CI {bounds(contrast, 5)}). "
        "It is an exploratory persistence check with no adjustment for calendar effects.",
        "",
        f"Night gross AOV (ratio of totals) was ₹{aov['treatment_mean']:,.2f} for free delivery and ₹{aov['control_mean']:,.2f} for control. "
        f"The difference was ₹{aov['effect']:+,.2f} with user-cluster delta CI {bounds(aov, 2)}. It is sensitive to changes in order mix.",
        "",
        "The pre-period precision check uses total pre-launch orders in a pooled-within-arm CUPED adjustment. "
        "Adjusted estimates and weekly and city details are in [experiment metrics](experiment_metrics.csv). "
        "Missing exposure logs, unknown allocation details, possible shared capacity effects, and the accounting assumptions limit interpretation. "
        "Exploratory and economic confidence intervals are pointwise.",
    ]
    return "\n".join(lines) + "\n"


def write_reports(destination, result):
    (destination / "experiment_results.json").write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    (destination / "EXPERIMENT_READOUT.md").write_text(report(result), encoding="utf-8")
    metrics = [{"analysis": "primary", "metric": PRIMARY, "unit": metric_unit(PRIMARY),
                **{key: value for key, value in result["primary"].items() if not isinstance(value, dict)},
                **{f"relative_{key}": value for key, value in result["primary"]["relative_lift"].items()}}]
    metrics += [{"analysis": "secondary", "metric": name, "unit": metric_unit(name), **stats}
                for name, stats in result["secondary"].items()]
    exploratory_results = result["exploratory"]
    for group in ("customer_city", "weekly_night_orders"):
        metrics += [{"analysis": group, "metric": PRIMARY, "unit": metric_unit(PRIMARY), **row}
                    for row in exploratory_results[group]]
    metrics.append({"analysis": "exploratory", "metric": "late_minus_early_weekly_night_effect",
                    "unit": "orders/assigned user/week", **exploratory_results["late_minus_early_weekly_night_effect"]})
    metrics.append({"analysis": "exploratory", "metric": "night_gross_aov", "unit": "INR/order",
                    **exploratory_results["night_gross_aov_ratio_of_totals"]})
    metrics += [{"analysis": "supplementary_cuped", "metric": name, "unit": metric_unit(name), **row}
                for name, row in exploratory_results["cuped_pre_total_orders"].items() if row is not None]
    write_csv(destination / "experiment_metrics.csv", metrics)
    write_csv(destination / "experiment_economics.csv", result["economics"] + [
        {"kind": "shared_overhead", "metric": "night_service_fixed_cost", "unit": "INR",
         "shared_amount": result["shared_night_overhead"]["fixed_cost_paise"] / 100,
         "eligible_store_nights": result["shared_night_overhead"]["eligible_store_nights"]},
    ])
    write_csv(destination / "experiment_balance.csv", result["balance"])


def run(root=ROOT, output=None):
    root = Path(root).resolve()
    output = (root / "reports" if output is None else Path(output)).resolve()
    originals_path = root / "zippto_night_owl_v1.1"
    require(output != originals_path and originals_path not in output.parents, "Output overlaps original dataset")
    hashes = source_hashes(root)
    canonical, financial = (root / "processed" / name for name in ("night_owl.sqlite", "financial.sqlite"))
    p4_path, p5_path = (root / "reports" / name for name in ("answer_table.json", "verification_results.json"))
    inputs = (canonical, financial, p4_path, p5_path)
    fingerprints = {path.name: digest(path) for path in inputs}
    p4 = json.loads(p4_path.read_text(encoding="utf-8"))
    p5 = json.loads(p5_path.read_text(encoding="utf-8"))
    require(p5["status"] == "passed" and 12 in p5["matched_questions"], "Independent Q12 verification is unavailable")
    cohort, fixed = load_cohort(canonical, financial)
    result = analyze(cohort, fixed, p4, p5)
    result["input_hashes"] = {"original": hashes, "canonical_and_verification": fingerprints}
    result["scope"] = {"start_ist_inclusive": LAUNCH.isoformat(), "end_ist_exclusive": END.isoformat(),
                       "night_ist": "[00:00, 04:00)", "unit": "assigned user", "primary": PRIMARY,
                       "secondary_adjustment": "Holm family-wise correction on 12 tests"}
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p6-stage-", dir=output) as temporary:
        stage = Path(temporary)
        write_reports(stage, result)
        require(hashes == source_hashes(root) and fingerprints == {path.name: digest(path) for path in inputs},
                "Original, canonical or verified answer artifacts changed during P6")
        for artifact in sorted(stage.iterdir()):
            artifact.replace(output / artifact.name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Optional alternate directory for P6 reports")
    arguments = parser.parse_args()
    started = perf_counter()
    try:
        result = run(output=arguments.output_dir)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"P6 stopped: {exc}") from exc
    primary = result["primary"]
    print(f"Verified Q12 for {primary['treatment_n'] + primary['control_n']:,} assigned users. "
          f"Published P6 reports in {perf_counter() - started:.2f}s.")


if __name__ == "__main__":
    main()
