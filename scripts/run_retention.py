"""P7 customer behaviour and retention on validated canonical deliveries."""

import argparse
import csv
import json
from datetime import datetime
from fractions import Fraction
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

if __package__:
    from . import retention_analysis as retention
    from .run_experiment import ARMS, digest, read_only
    from .verify_answers import ROOT, source_hashes
else:
    import retention_analysis as retention
    from run_experiment import ARMS, digest, read_only
    from verify_answers import ROOT, source_hashes


def canonical_histories(canonical, financial):
    with read_only(canonical) as db:
        assignments = db.execute(
            "SELECT customer_id, experiment_group FROM experiment_assignments ORDER BY customer_id"
        ).fetchall()
        delivered = db.execute("SELECT COUNT(*) FROM delivered_orders").fetchone()[0]
    with read_only(financial) as db:
        rows = db.execute("""
            SELECT order_id, customer_id, ist_timestamp, is_night, gmv_paise,
                   refunded_gmv_paise, primary_contribution_before_fixed_q4,
                   promo_code, discount_paise, delivery_fee_paise
            FROM order_financials
        """)
        orders = (retention.Order(oid, uid, datetime.fromisoformat(stamp), is_night, *fields)
                  for oid, uid, stamp, is_night, *fields in rows)
        histories = retention.collect_histories(assignments, orders)
    accounted = sum(h.pre_orders + h.day_orders + len(h.nights) for h in histories.values())
    retention.require(accounted == delivered, "P7 delivered population does not reconcile to P2")
    return histories


def verify_prior_results(result, p4, p5, p6, finance):
    behaviour = result["behaviour"]
    pair = (behaviour["repeat_night_customers"], behaviour["unique_night_customers"])
    q8 = next(question["results"][0] for question in p4["questions"] if question["number"] == 8)
    verified = p5["reference"]["answers"]["8"][0]
    retention.require(p5["status"] == "passed" and 8 in p5["matched_questions"], "Q8 independent verification unavailable")
    for source in (q8, verified):
        retention.require(pair == (source["numerator"], source["denominator"]), "P7 count disagrees with Q8")
        exact = source["exact_answer"]
        retention.require(100 * Fraction(*pair) == Fraction(exact["numerator"], exact["denominator"]),
                          "P7 repeat rate disagrees with the exact Q8 percentage")
    assigned = next(row for row in result["experiment"] if row["metric"] == "at_least_two_night_orders")
    p6_repeat = p6["secondary"]["night_repeat_probability"]
    for arm, prefix in zip(ARMS, ("treatment", "control")):
        expected = p6["integrity"]["arms"][arm]
        night_buyers = next(row[f"{prefix}_n"] for row in result["experiment"]
                            if row["scope"] == "observed_night_buyers_descriptive" and row["metric"] == "at_least_two_night_orders")
        night_orders = sum(row["night_orders"] for row in result["weekly"] if row["arm"] == arm)
        retention.require(assigned[f"{prefix}_n"] == expected["assigned_users"]
                          and night_buyers == expected["assigned_users"] - expected["zero_night_order_users"]
                          and night_orders == expected["night_orders"],
                          "P7 buyer or assignment counts disagree with P6")
        retention.require(isclose(assigned[f"{prefix}_mean"], p6_repeat[f"{prefix}_mean"], rel_tol=0, abs_tol=1e-15),
                          "P7 assigned repeat probability disagrees with P6")
    actual = behaviour["night_financials"]
    expected = finance["post_launch"]["night"]
    retention.require(behaviour["night_orders"] == expected["order_count"] and
                      (actual["gross_gmv_paise"], actual["refund_paise"], actual["contribution_before_fixed_q4"]) ==
                      (expected["gmv_paise"], expected["refunded_gmv_paise"], expected["primary_contribution_before_fixed_q4"]),
                      "P7 customer financials disagree with P3 night economics")
    chunks = result["retention"]
    retention.require(chunks["kaplan_meier"]["observed_second_orders"] == pair[0]
                      and sum(row["new_night_customers"] for row in result["weekly"] if row["arm"] == "all") == pair[1],
                      "P7 first or second order populations disagree with Q8")
    retention.require(sum(row["night_orders"] for row in result["promotions"]["segments"]) == behaviour["night_orders"],
                      "Promotional cells do not account for all night orders")
    return {"q8_exact": {"numerator": pair[0], "denominator": pair[1], "percent_fraction": str(100 * Fraction(*pair))},
            "p6_assigned_users_and_night_orders_match": True, "p6_assigned_repeat_rate_matches": True,
            "p3_night_financial_totals_match": True, "promo_and_cohort_populations_match": True}


def write_csv(path, rows):
    rows = iter(rows)
    first = next(rows)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, first.keys())
        writer.writeheader()
        writer.writerow(first)
        writer.writerows(rows)


def write_sparse_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def pct(value):
    return "—" if value is None else f"{value * 100:.2f}%"


def render_report(result):
    b, followup = result["behaviour"], result["retention"]
    km = followup["kaplan_meier"]
    lines = [
        "# P7 customer behaviour and retention", "",
        "This readout uses validated delivered placements from 28 September through 22 November 2026 IST. "
        "Cohort day zero is the first observed qualifying night order since launch. "
        "See [retention methodology](../docs/RETENTION_METHODOLOGY.md) for populations, censoring and output definitions.", "",
        "## Night buyers and frequency", "",
        f"There were **{b['unique_night_customers']:,}** night buyers and **{b['night_orders']:,}** night orders. "
        f"**{b['one_time_night_customers']:,}** bought once and **{b['repeat_night_customers']:,}** bought at least twice "
        f"({pct(b['repeat_rate_q8'])}, exact Q8 match). Median frequency was {b['median_night_orders']:g} "
        f"and mean frequency {b['mean_night_orders']:.2f} night orders per buyer.", "",
        "| Night order count | Customers |", "| --- | ---: |",
    ]
    lines += [f"| {label} | {count:,} |" for label, count in b["night_order_frequency_bands"].items()]
    lines += [
        "",
        "Post-launch customer mix across all assignments: " + ", ".join(
            f"{count:,} {label.replace('_', ' ')}" for label, count in b["post_launch_customer_mix"].items()
        ) + ". Customer-level GMV, parent-attributed refunds and P3 primary contribution before fixed costs "
        "are available for all post-launch orders and night orders separately in [customer segments](customer_segments.csv).",
        "",
        f"The median gap across consecutive night-order pairs was {b['consecutive_night_gaps']['median_days']:.2f} days. "
        f"Among observed repeaters the median time from first to second night order was "
        f"{b['observed_time_to_second']['median_days']:.2f} days. The Kaplan–Meier median was "
        f"{km['median_elapsed_seconds'] / retention.DAY_SECONDS:.2f} days with {km['right_censored']:,} buyers censored. "
        "These estimates cover different populations. Same-day distinct orders remain valid repeats.", "",
        "| Horizon | Mature buyers | Observed repeats | Complete-window repeat | Kaplan–Meier repeat |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for days in retention.HORIZONS:
        metrics = followup["fixed_horizons"][str(days)]
        estimated = km["horizons"][str(days)]
        lines.append(f"| {days} days | {metrics['eligible_customers']:,} | {metrics['retained_customers']:,} | "
                     f"{pct(metrics['rate'])} | {pct(estimated['cumulative_repeat'])} |")
    lines += [
        "", "## Weekly retention and activity", "",
        "Week 1 is the Monday–Sunday calendar week after acquisition. Each cell uses the starting cohort size. "
        "A dash marks an unobservable future week. Pooled rates weight by customers in cohorts with observable follow-up at that offset.", "",
        "| Cohort start | Buyers | W1 | W2 | W3 | W4 | W5 | W6 | W7 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    overall = {}
    for row in followup["cohorts"]:
        if row["arm"] == "all" and row["metric"] == "calendar_week_retention":
            overall.setdefault(row["cohort_week_start_ist"], (row["cohort_size"], []))[1].append(pct(row["rate"]))
    lines.extend(f"| {cohort} | {size:,} | {' | '.join(values)} |" for cohort, (size, values) in overall.items())
    lines.append("| Pooled observable | varies | " + " | ".join(pct(row["rate"]) for row in followup["calendar_retention"]) + " |")
    lines += ["", "Weekly activity counts show the difference between active, returning and first-observed night buyers.", "",
              "| Week | Start IST | Active night buyers | New night buyers | Returning night buyers | Night orders | Promo-coded orders | Zero-fee orders |",
              "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in result["weekly"]:
        if row["arm"] == "all":
            counts = ("active_night_customers", "new_night_customers", "returning_night_customers", "night_orders",
                      "promo_code_orders", "zero_fee_orders")
            lines.append(f"| {row['week_since_launch']} | {row['week_start_ist']} | " + " | ".join(f"{row[key]:,}" for key in counts) + " |")
    lines += [
        "", "## Retention by assignment", "",
        "All-assigned Welch intention-to-treat contrasts retain zero-order users. The four tests use Holm correction. "
        "Inference relies on the assignment assumptions documented in P6.", "",
        "| Outcome | Free delivery | Control | Difference | Pointwise 95% CI | Holm p |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["experiment"]:
        if row["scope"] == "assigned_itt":
            factor = 1 if row["metric"] == "total_active_purchasing_weeks" else 100
            means = [f"{row[key]:.3f} weeks" if factor == 1 else pct(row[key]) for key in ("treatment_mean", "control_mean")]
            unit = "weeks" if factor == 1 else "pp"
            adjusted = f"{row['holm_p_value']:.4g}" if row["holm_p_value"] is not None else "—"
            lines.append(f"| {row['metric'].replace('_', ' ')} | {means[0]} | {means[1]} | "
                         f"{factor * row['effect']:+.3f} {unit} | [{factor * row['ci_lower']:.3f}, {factor * row['ci_upper']:.3f}] | {adjusted} |")
    lines += [
        "", "The buyer-only proportions below and arm-specific cohorts condition on observed night buying, a post-assignment event. "
        "The buyer groups can differ in composition because of selection into buying. "
        "These figures describe buyers and carry no randomized causal interpretation.", "",
        "| Buyer-only outcome | Free delivery (count / eligible) | Control (count / eligible) |",
        "| --- | ---: | ---: |",
    ]
    for row in result["experiment"]:
        if row["scope"] == "observed_night_buyers_descriptive":
            entries = [f"{pct(row[f'{prefix}_mean'])} ({row[f'{prefix}_numerator']:,}/{row[f'{prefix}_n']:,})"
                       if row[f"{prefix}_n"] else "—" for prefix in ("treatment", "control")]
            lines.append(f"| {row['metric'].replace('_', ' ')} | {entries[0]} | {entries[1]} |")
    lines += [
        "", "## Recorded incentives and order frequency", "",
        "A promo code, a positive merchandise discount and a zero recorded delivery fee are tracked separately. "
        "They can overlap. The segment table in JSON crosses code and discount level with fee status, assignment, buyer frequency and order sequence.", "",
        "| Arm | Sequence | Orders | Promo-coded | Positive discount | Zero fee | Any observed marker |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["promotions"]["stage_totals"]:
        counts = ("promo_code_orders", "positive_discount_orders", "zero_fee_orders", "any_recorded_incentive_orders")
        lines.append(f"| {row['arm']} | {row['sequence_stage']} | {row['night_orders']:,} | "
                     + " | ".join(pct(retention.rate(row[key], row["night_orders"])) for key in counts) + " |")
    overall_stage = {row["sequence_stage"]: row for row in result["promotions"]["stage_totals"] if row["arm"] == "all"}
    first, later = overall_stage["first"], overall_stage["subsequent"]
    lines += [
        "", f"Promo codes appeared on {pct(retention.rate(later['promo_code_orders'], later['night_orders']))} "
        f"of subsequent night orders and {pct(retention.rate(first['promo_code_orders'], first['night_orders']))} of first orders. "
        f"Zero fees appeared on {pct(retention.rate(later['zero_fee_orders'], later['night_orders']))} of subsequent orders. "
        "This higher zero-fee share coincides with the free-delivery arm's higher repeat volume. "
        "Within each arm the promo-coded shares are similar across order stages. "
        "The buyer sequence comparison and weekly trend describe purchasing while the offer was in force. "
        "There is no post-removal observation period. Promo codes and discounts were not separately assigned.", "",
        "## Pre-launch purchasing history", "",
        "| Pre-launch segment | Assigned | Night buyers | Adoption | Night repeaters | Repeat among buyers | Share of all night repeaters |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["pre_launch_behaviour"]:
        lines.append(f"| {row['pre_segment'].replace('_', ' ')} | {row['assigned_users']:,} | {row['night_customers']:,} | "
                     f"{pct(row['night_adoption_rate'])} | {row['repeat_night_customers']:,} | {pct(row['buyer_repeat_rate'])} | "
                     f"{pct(row['share_of_repeat_night_customers'])} |")
    frequent = next(row for row in result["pre_launch_behaviour"] if row["pre_segment"] == "previously_frequent")
    lines += [
        "", "Frequent means four or more observed pre-launch deliveries in eight weeks. Infrequent means one to three. "
        "No observed pre-launch purchase describes the data window. "
        f"Frequent customers supplied {pct(frequent['share_of_repeat_night_customers'])} of night repeaters "
        f"and {pct(retention.rate(frequent['assigned_users'], result['assigned_users']))} of assignments, "
        "so repeaters were only modestly overrepresented in this segment.", "",
        "## What the observations support", "",
        f"{b['repeat_night_customers']:,} buyers repeated and {b['multiple_night_week_customers']:,} purchased at night in multiple weeks. "
        "That supports observed repeat purchasing and some observed persistence. Calendar retention and returning counts show how that activity evolves "
        "among cohorts with follow-up.", "",
        f"P6 measured {result['p6_total_orders']['effect']:+.4f} total orders per assigned user under free delivery "
        f"(95% CI [{result['p6_total_orders']['ci_lower']:.4f}, {result['p6_total_orders']['ci_upper']:.4f}]). "
        "This is evidence about the assignment contrast during the experiment. Existing buying intensity, the offer, overlapping incentives and calendar effects "
        "can all explain repeat usage. Eight weeks, no observation after offer removal and no randomized service shutdown leave permanent habit formation, "
        "customer lifetime value and the long-term effect of night availability unestablished.",
    ]
    return "\n".join(lines) + "\n"


def run(root=ROOT, output=None):
    root = Path(root).resolve()
    output = (root / "reports" if output is None else Path(output)).resolve()
    source = root / "zippto_night_owl_v1.1"
    retention.require(output != source and source not in output.parents, "Output overlaps original data")
    canonical, financial = (root / "processed" / name for name in ("night_owl.sqlite", "financial.sqlite"))
    p4, p5, p6, p3 = (root / "reports" / name for name in (
        "answer_table.json", "verification_results.json", "experiment_results.json", "financial_reconciliation.json"))
    inputs = (canonical, financial, p4, p5, p6, p3, root / "processed/questions.sqlite",
              root / "reports/answer_table.csv", root / "reports/ANSWER_TABLE.md")
    originals = source_hashes(root)
    fingerprints = {path.name: digest(path) for path in inputs}
    histories = canonical_histories(canonical, financial)
    result = retention.analyze(histories)
    a4, a5, a6, a3 = (json.loads(path.read_text(encoding="utf-8")) for path in (p4, p5, p6, p3))
    result["validation"] = verify_prior_results(result, a4, a5, a6, a3)
    result["input_hashes"] = {"original": originals, "canonical_and_prior_reports": fingerprints}
    result["p6_total_orders"] = a6["secondary"]["total_orders"]
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".p7-stage-", dir=output) as temporary:
        stage = Path(temporary)
        (stage / "CUSTOMER_BEHAVIOUR.md").write_text(render_report(result), encoding="utf-8")
        (stage / "retention_results.json").write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2,
                                                                 allow_nan=False) + "\n", encoding="utf-8")
        write_sparse_csv(stage / "retention_cohorts.csv", result["retention"]["cohorts"])
        write_csv(stage / "customer_segments.csv", (retention.customer_row(uid, h) for uid, h in histories.items()))
        write_csv(stage / "weekly_customer_metrics.csv", result["weekly"])
        write_sparse_csv(stage / "experiment_retention.csv", result["experiment"])
        retention.require(originals == source_hashes(root) and fingerprints == {path.name: digest(path) for path in inputs},
                          "Original data or previously verified artifacts changed during P7")
        for path in sorted(stage.iterdir()):
            path.replace(output / path.name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Optional alternate P7 report destination")
    arguments = parser.parse_args()
    started = perf_counter()
    try:
        result = run(output=arguments.output_dir)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"P7 stopped: {exc}") from exc
    q8 = result["validation"]["q8_exact"]
    print(f"Reconciled Q8 ({q8['numerator']:,}/{q8['denominator']:,}) and "
          f"{result['assigned_users']:,} assignments. Published P7 reports in {perf_counter() - started:.2f}s.")


if __name__ == "__main__":
    main()
