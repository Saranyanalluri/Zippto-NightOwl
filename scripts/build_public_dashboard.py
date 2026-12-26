"""Export the reviewed public dashboard panels from the frozen local build."""

import json

from . import dashboard_data as data
from .verify_release import integrity


DESTINATION = data.ROOT / "public_data/dashboard.json"
MIN_BUYERS = 50


def fields(row, names):
    return {name: row[name] for name in names.split()}


def operations():
    orders, ledger, _ = data.load_operations()
    orders["band"] = orders.is_night.map({1: "Night", 0: "Day"})

    def aggregate(keys):
        rows = orders.groupby(keys).agg(
            orders=("customer_id", "size"), buyers=("customer_id", "nunique"),
            gmv_paise=("gmv_paise", "sum"),
            primary_contribution_before_fixed_q4=("primary_contribution_before_fixed_q4", "sum"),
            on_time_orders=("on_time_orders", "sum"), known_durations=("known_durations", "sum"),
        )
        if (rows.buyers < MIN_BUYERS).any():
            raise ValueError("An operations cell has too few distinct buyers for this export")
        return rows.drop(columns="buyers").astype("int64").reset_index().to_dict("records")

    fixed = ledger.groupby(["city", "week_start_ist"]).fixed_paise.agg(fixed_paise="sum", eligible_store_nights="size")
    return {"city_weeks": aggregate(["city", "week_start_ist", "band"]),
            "network_hours": aggregate(["ist_hour"]), "fixed": fixed.reset_index().to_dict("records")}


def panels():
    p2, p3, p4, p5, p6, p7, p8 = (data.read_report(name + ".json") for name in (
        "cleaning_reconciliation", "financial_reconciliation", "answer_table", "verification_results",
        "experiment_results", "retention_results", "profitability_results"))
    answers = {"questions": [{"number": q["number"], "results": [fields(r, "label display_answer unit")
                              for r in q["results"]]} for q in p4["questions"]]}
    bridge = fields(p8["waterfall"]["primary"], "margin_on_gross_gmv_q4 discount_impact_q4 delivery_fee_q4 "
                    "rider_q4 packaging_q4 fixed_q4 contribution_after_fixed_q4")
    profitability = {
        "waterfall": {"primary": bridge},
        "overall": fields(p8["overall"], "orders gross_gmv_paise refund_paise discount_paise delivery_fee_paise "
                          "merchandise_revenue_q4 rider_cost_paise packaging_cost_paise fixed_cost_paise store_nights "
                          "avg_orders_per_store_night primary_after_fixed_q4 "
                          + " ".join(f"{key}_before_fixed_q4" for key in data.model.REFUNDS)),
        "city": [fields(row, "city primary_after_fixed_q4") for row in p8["city"]],
        "decisions": [fields(row, "city grain train_action holdout_same_rule_action")
                      for row in p8["decisions"] if row["grain"] == "city"],
        "break_even": [fields(row, "grain refund_treatment required_orders_per_store_night")
                       for row in p8["break_even"] if row["grain"] == "overall"],
        "pricing_anchor": fields(p8["pricing_anchor"], "central_sensitivity_per_inr"),
        "config": {"price_response_multipliers": fields(p8["config"]["price_response_multipliers"], "low anchor high")},
    }
    primary = fields(p6["primary"], "treatment_mean control_mean ci_lower ci_upper effect p_value")
    primary["bootstrap"] = fields(p6["primary"]["bootstrap"], "absolute_ci_95 replicates")
    primary["relative_lift"] = fields(p6["primary"]["relative_lift"], "percent ci_lower_percent ci_upper_percent")
    endpoints = "night_conversion night_repeat_probability day_orders total_orders delivery_fees primary_net_revenue variable_costs primary_contribution"
    experiment = {
        "primary": primary,
        "integrity": {"arms": {arm: fields(p6["integrity"]["arms"][arm], "night_orders assigned_users") for arm in data.ARMS}},
        "secondary": {key: fields(p6["secondary"][key], "effect ci_lower ci_upper holm_p_value") for key in endpoints.split()},
        "economics": [fields(row, "kind metric scaled_effect") for row in p6["economics"] if row["kind"] == "incremental"
                      and row["metric"] in {"primary_net_revenue", "delivery_fees", "variable_costs", "primary_contribution"}],
    }
    frequency = p7["behaviour"]["night_orders_per_customer"]
    buckets = [{"night_orders": str(row["night_orders"]), "customers": row["customers"]}
               for row in frequency if row["night_orders"] < 9]
    buckets.append({"night_orders": "9+", "customers": sum(row["customers"] for row in frequency if row["night_orders"] >= 9)})
    counts = "rate retained_customers eligible_customers"
    cohorts = [fields(row, "arm metric cohort_week_start_ist week_offset " + counts) for row in p7["retention"]["cohorts"]
               if row["arm"] == "all" and row["metric"] == "calendar_week_retention"]
    horizons = {day: fields(row, counts) for day, row in p7["retention"]["fixed_horizons"].items()}
    if (any(row["customers"] < MIN_BUYERS for row in buckets) or
            any(min(row["retained_customers"], row["eligible_customers"] - row["retained_customers"]) < MIN_BUYERS
                for row in [*cohorts, *horizons.values()] if row["rate"] is not None)):
        raise ValueError("A retention cell has too few buyers for this export")
    retention = {
        "behaviour": {**fields(p7["behaviour"], "unique_night_customers repeat_rate_q8 multiple_night_week_customers"),
                      "night_orders_per_customer": buckets},
        "retention": {"cohorts": cohorts, "fixed_horizons": horizons},
        "experiment": [fields(row, "scope metric treatment_n control_n effect ci_lower ci_upper holm_p_value")
                       for row in p7["experiment"] if row["scope"] == "assigned_itt"],
    }
    return {
        "financial_reconciliation.json": {"post_launch": {band: fields(row, "order_count gmv_paise net_gmv_paise primary_contribution_after_fixed_q4")
                                                         for band, row in p3["post_launch"].items()}},
        "answer_table.json": answers,
        "cleaning_reconciliation.json": {"waterfall": [fields(row, "stage rows remaining_rows") for row in p2["waterfall"]]},
        "verification_results.json": {"summary": fields(p5["summary"], "matched_questions matched_prior_checks prior_checks detected_mutations mutations")},
        "profitability_results.json": profitability,
        "experiment_results.json": experiment,
        "retention_results.json": retention,
    }


def build():
    before = integrity()
    payload = {"operations": operations(), "panels": panels()}
    if integrity() != before:
        raise ValueError("Frozen local inputs changed during export")
    DESTINATION.parent.mkdir(exist_ok=True)
    DESTINATION.write_bytes((json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                                       allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    build()
