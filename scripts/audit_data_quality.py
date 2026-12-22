"""Profile immutable v1.1 inputs and write only aggregate audit artifacts."""

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATASET = "zippto_night_owl_v1.1"
START = pd.Timestamp("2026-08-03")
LAUNCH = pd.Timestamp("2026-09-28")
END = pd.Timestamp("2026-11-23")
IST_OFFSET = pd.Timedelta(minutes=330)
UTC_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
IST_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}"
CITIES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    "mumbai": "Mumbai", "bombay": "Mumbai",
}
ARMS = ("control", "free_delivery")
STATUSES = ("DELIVERED", "CANCELLED", "REFUNDED")


def verify_inputs(root):
    inventory = (root / "docs/DATASET_INVENTORY.md").read_text(encoding="utf-8")
    expected = dict(re.findall(r"^\| ([^|]+) \| `([0-9a-f]{64})` \|$", inventory, re.M))
    dataset = root / DATASET
    files = {p.name: p for p in dataset.iterdir() if p.is_file()}
    files.update({name: root / name for name in ("Core requirements.txt", "The 12 business questions.txt")})
    if expected.keys() != files.keys():
        raise ValueError("Inventory and original input names differ")
    actual = {}
    for name, path in sorted(files.items()):
        with path.open("rb") as stream:
            actual[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual[name] != expected[name]:
            raise ValueError(f"SHA-256 differs from Phase 0 for {name}")
    return actual


def parse_times(values):
    """Return literal timestamp family, IST wall time, and UTC date rollover."""
    utc = values.str.fullmatch(UTC_PATTERN)
    ist = values.str.fullmatch(IST_PATTERN)
    family = pd.Series("unrecognized", index=values.index)
    family.loc[utc] = "UTC"
    family.loc[ist] = "IST"
    family.loc[values.eq("")] = "blank"
    utc_clock = pd.to_datetime(values.where(utc), format="%Y-%m-%dT%H:%M:%SZ", errors="coerce")
    utc_as_ist = utc_clock + IST_OFFSET
    local = pd.to_datetime(values.where(ist), format="%Y-%m-%d %H:%M:%S", errors="coerce")
    local.loc[utc] = utc_as_ist.loc[utc]
    rollover = utc_clock.notna() & utc_clock.dt.normalize().ne(utc_as_ist.dt.normalize())
    return family, local, rollover


def classify_window(local):
    return local.ge(LAUNCH), local.dt.hour.lt(4)


def refund_parent_keys(ids):
    return ids.str.extract(r"^(O[0-9]{7})-R$", expand=False)


def amount_cents(values):
    valid = values.str.fullmatch(r"-?[0-9]+(?:\.[0-9]{1,2})?")
    return pd.to_numeric(values.where(valid), errors="coerce").mul(100).round().astype("Int64")


def tally(series):
    return {str(key): int(value) for key, value in series.value_counts().sort_index().items()}


def counts(**masks):
    return {name: int(mask.sum()) for name, mask in masks.items()}


def bounds(series):
    values = series.dropna()
    return {"min": str(values.min()), "max": str(values.max())} if len(values) else None


def key_audit(frame, key):
    duplicates = frame[key].duplicated(keep=False)
    return {
        "rows": len(frame),
        **counts(blank_key_rows=frame[key].eq(""), repeated_key_rows=duplicates),
        "distinct_keys": int(frame[key].nunique()),
        "repeated_keys": int(frame.loc[duplicates, key].nunique()),
        "exact_surplus_rows": int(frame.duplicated().sum()),
    }


def duplicate_audit(raw, local, city):
    repeated = raw.order_id.duplicated(keep=False)
    exact = raw.duplicated()
    distinct = raw.loc[~exact]
    variants = distinct[distinct.order_id.duplicated(keep=False)]
    canonical = variants.assign(created_at=local, city=city, source_system="")
    valid = local.loc[variants.index].notna() & city.loc[variants.index].notna()
    inconsistent = canonical.groupby("order_id").nunique(dropna=False).gt(1).any(axis=1)
    unresolved = inconsistent.index[inconsistent].union(variants.loc[~valid, "order_id"].unique())
    changes = variants.groupby("order_id").nunique(dropna=False).gt(1)
    by_fields = changes.apply(lambda row: ", ".join(row.index[row]), axis=1)
    return {
        **key_audit(raw, "order_id"),
        "exact_duplicate_groups": len(raw.loc[exact].drop_duplicates()),
        "rows_in_exact_groups": int(raw.duplicated(keep=False).sum()),
        "same_id_surplus_rows": int(raw.order_id.duplicated().sum()),
        "nonidentical_ids": int(variants.order_id.nunique()),
        "rows_in_nonidentical_ids": int(raw.order_id.isin(variants.order_id).sum()),
        "nonidentical_surplus_rows": int(len(distinct) - distinct.order_id.nunique()),
        "nonidentical_ids_by_changed_fields": tally(by_fields),
        "unresolved_ids_after_normalization": len(unresolved),
        "rows_in_unresolved_ids": int(raw.order_id.isin(unresolved).sum()),
        "max_raw_rows_per_id": int(raw.order_id.value_counts().max()),
    }


def audit_refunds(orders, duplicates):
    refunds = orders[orders.status.eq("REFUNDED")].copy()
    refunds["parent_key"] = refund_parent_keys(refunds.order_id)
    parent_sizes = orders.order_id.value_counts()
    raw_parent_counts = refunds.parent_key.map(parent_sizes).fillna(0).astype(int)
    parents = orders.drop_duplicates("order_id").set_index("order_id")
    pair_rows = refunds.join(parents, on="parent_key", rsuffix="_parent", validate="many_to_one")
    distinct = pair_rows.drop_duplicates("order_id")
    matched = distinct[distinct.status_parent.notna()]
    lag = (matched.local - matched.local_parent).dt.total_seconds()
    comparison = -matched.gmv_cents - matched.gmv_cents_parent
    per_parent = distinct.groupby("parent_key").size()
    raw_per_parent = refunds.groupby("parent_key").size()
    aggregate_amount = -matched.groupby("parent_key").gmv_cents.sum(min_count=1)
    samples = matched.drop_duplicates(subset=["source_system", "source_system_parent"]).head(4)
    evidence_fields = [
        "source_record", "order_id", "created_at", "gmv", "source_record_parent",
        "parent_key", "created_at_parent", "gmv_parent",
    ]
    cross_launch = pd.crosstab(
        matched.post_launch_parent.map({True: "on_or_after", False: "before"}),
        matched.post_launch.map({True: "on_or_after", False: "before"}),
    ).reindex(index=["before", "on_or_after"], columns=["before", "on_or_after"], fill_value=0)
    return {
        "raw_rows": len(refunds),
        "distinct_ids": len(distinct),
        "duplicate_surplus_rows": len(refunds) - len(distinct),
        "exact_surplus_rows": int(duplicates.loc[refunds.index].sum()),
        "nonidentical_surplus_rows": len(refunds) - len(distinct) - int(duplicates.loc[refunds.index].sum()),
        "literal_matches_to_delivered_rows": int(refunds.order_id.isin(orders.loc[orders.status.eq("DELIVERED"), "order_id"]).sum()),
        **counts(
            invalid_suffix_rows=refunds.parent_key.isna(),
            matched_raw_rows=raw_parent_counts.gt(0),
            unmatched_raw_rows=raw_parent_counts.eq(0),
            matched_distinct_ids=distinct.status_parent.notna(),
            unmatched_distinct_ids=distinct.status_parent.isna(),
            linked_to_non_delivered=matched.status_parent.ne("DELIVERED"),
            parents_with_multiple_raw_refund_rows=raw_per_parent.gt(1),
            parents_with_multiple_distinct_refund_ids=per_parent.gt(1),
            distinct_amount_above_parent=comparison.gt(0),
            distinct_amount_equal_parent=comparison.eq(0),
            distinct_amount_below_parent=comparison.lt(0),
            parents_with_aggregate_refunds_above_gmv=aggregate_amount.gt(parents.gmv_cents.reindex(aggregate_amount.index)),
            refund_precedes_parent=lag.lt(0),
            missing_pair_timestamps=lag.isna(),
            different_ist_date=matched.local.dt.date.ne(matched.local_parent.dt.date),
            different_night_band=matched.night.ne(matched.night_parent),
        ),
        "matched_distinct_parent_ids": int(matched.parent_key.nunique()),
        "field_mismatches": counts(**{
            name: matched[name].ne(matched[name + "_parent"])
            for name in ("customer_id", "store_id", "rider_id", "is_test", "city_canonical")
        }),
        "lag_seconds": bounds(lag),
        "launch_matrix_parent_by_refund_distinct_ids": cross_launch.to_dict(orient="index"),
        "join_fanout": {
            "unchecked_raw_inner_join_rows": int(raw_parent_counts.sum()),
            "extra_rows_from_repeated_parent_ids": int(raw_parent_counts.sub(1).clip(lower=0).sum()),
            "distinct_refund_to_distinct_parent_rows": len(matched),
        },
        "sample_mapping_records": samples[evidence_fields].to_dict(orient="records"),
    }


def audit_experiment(orders, assignments, customers):
    assignment_ids = assignments.customer_id
    assignment_dates = pd.to_datetime(assignments.assigned_at, format="%Y-%m-%d", errors="coerce")
    signup = pd.to_datetime(
        assignments.customer_id.map(customers.drop_duplicates("customer_id").set_index("customer_id").signup_date),
        format="%Y-%m-%d", errors="coerce",
    )
    placements = orders[orders.status.isin(("DELIVERED", "CANCELLED")) & orders.is_test.eq("False")]
    launch_delivered = placements[placements.status.eq("DELIVERED") & placements.in_post_launch_study]
    night_delivered = launch_delivered[launch_delivered.night]
    checks = {
        **key_audit(assignments, "customer_id"),
        "arm_counts": tally(assignments.experiment_group),
        "assignment_dates": tally(assignments.assigned_at),
        "missing_by_column": counts(**{name: assignments[name].eq("") for name in assignments}),
        **counts(
            conflicting_ids=assignments.groupby("customer_id").experiment_group.nunique().gt(1),
            ids_with_conflicting_assignment_dates=assignments.groupby("customer_id").assigned_at.nunique().gt(1),
            customers_without_assignment=~customers.customer_id.isin(assignment_ids),
            assignments_without_customer=~assignment_ids.isin(customers.customer_id),
            unexpected_group=~assignments.experiment_group.isin(ARMS),
            invalid_date=assignment_dates.isna(),
            assigned_before_signup=assignment_dates.lt(signup),
            assigned_off_launch_date=assignment_dates.notna() & assignment_dates.ne(LAUNCH),
            non_test_placement_rows_without_assignment=~placements.customer_id.isin(assignment_ids),
        ),
    }
    checks["by_arm"] = {}
    assignment_lookup = assignments.drop_duplicates("customer_id").set_index("customer_id").experiment_group
    assignment_sizes = orders.customer_id.map(assignment_ids.value_counts()).fillna(0)
    checks["raw_order_assignment_left_join_rows"] = int(assignment_sizes.clip(lower=1).sum())
    checks["unassigned_raw_order_rows"] = int(assignment_sizes.eq(0).sum())
    launch_nights_by_id = night_delivered.drop_duplicates("order_id")
    for arm in ARMS:
        users = assignment_ids[assignments.experiment_group.eq(arm)].drop_duplicates()
        arm_nights = launch_nights_by_id[launch_nights_by_id.customer_id.map(assignment_lookup).eq(arm)]
        arm_rows = night_delivered[night_delivered.customer_id.map(assignment_lookup).eq(arm)]
        arm_delivered = placements[placements.status.eq("DELIVERED") & placements.customer_id.map(assignment_lookup).eq(arm)]
        checks["by_arm"][arm] = {
            **counts(
                assigned_users_without_any_raw_event=~users.isin(orders.customer_id),
                assigned_users_without_any_non_test_placement=~users.isin(placements.customer_id),
                assigned_users_without_post_launch_delivered=~users.isin(launch_delivered.customer_id),
                assigned_users_without_post_launch_night_delivered=~users.isin(night_delivered.customer_id),
                raw_zero_fee_night_delivered_rows=arm_rows.fee_cents.eq(0),
                raw_positive_fee_night_delivered_rows=arm_rows.fee_cents.gt(0),
                raw_zero_fee_prelaunch_delivered_rows=arm_delivered.local.lt(LAUNCH) & arm_delivered.fee_cents.eq(0),
                raw_zero_fee_post_launch_day_delivered_rows=arm_delivered.in_post_launch_study & ~arm_delivered.night & arm_delivered.fee_cents.eq(0),
                distinct_users_with_zero_fee_night_delivery=users.isin(arm_nights.loc[arm_nights.fee_cents.eq(0), "customer_id"]),
                distinct_users_with_positive_fee_night_delivery=users.isin(arm_nights.loc[arm_nights.fee_cents.gt(0), "customer_id"]),
            ),
            "post_launch_night_promo_counts_raw": tally(arm_rows.promo_code),
        }
    checks["timing_resolution"] = "Date only, no exposure or assignment time of day"
    return checks


def audit_store_costs(orders, stores, riders, hourly, costs):
    eligible = stores[stores.night_enabled.eq("True")]
    days = pd.date_range(LAUNCH, END, inclusive="left")
    calendar = pd.MultiIndex.from_product([eligible.store_id, days], names=["store_id", "date"])
    nights = orders[
        orders.night & orders.in_post_launch_study & orders.status.eq("DELIVERED") & orders.is_test.eq("False")
    ].assign(date=lambda rows: rows.local.dt.normalize())
    activity = nights.groupby(["store_id", "date"]).size().reindex(calendar, fill_value=0)
    empty = activity.eq(0).rename("empty").reset_index()
    city_counts = pd.crosstab(stores.city, stores.night_enabled).to_dict(orient="index")
    hour_keys = pd.to_numeric(hourly.hour, errors="coerce")
    hour_costs = amount_cents(hourly.rider_cost_per_order)
    day_counts = pd.DataFrame({"active": activity.gt(0)}).reset_index().groupby("date").active.sum()
    disabled_deliveries = orders[
        orders.night & orders.status.eq("DELIVERED")
        & orders.store_id.isin(stores.loc[stores.night_enabled.eq("False"), "store_id"])
    ]
    return {
        "store_key": key_audit(stores, "store_id"),
        "rider_key": key_audit(riders, "rider_id"),
        "store_counts_by_city_and_enabled": city_counts,
        "night_enabled_stores": len(eligible),
        "invalid_flag_rows": int((~stores.night_enabled.isin(("True", "False"))).sum()),
        "unknown_store_city_rows": int((~stores.city.isin(CITIES.values())).sum()),
        "unknown_rider_city_rows": int((~riders.city.isin(CITIES.values())).sum()),
        "rider_hour_key": key_audit(hourly, "hour"),
        "missing_hours": sorted(set(range(24)) - set(hour_keys.dropna())),
        "invalid_hour_rows": int((~hour_keys.isin(range(24))).sum()),
        "invalid_rider_cost_rows": int((hour_costs.isna() | hour_costs.lt(0)).sum()),
        "rider_cost_amounts_by_hour": dict(zip(hourly.hour, hourly.rider_cost_per_order)),
        "cost_sheet": costs,
        "calendar_start": str(days[0].date()),
        "calendar_end_inclusive": str(days[-1].date()),
        "eligible_nights": len(days),
        "eligible_store_nights": len(calendar),
        "active_eligible_store_nights": int(activity.gt(0).sum()),
        "zero_order_eligible_store_nights": int(activity.eq(0).sum()),
        "dates_with_any_zero_order_store": int(day_counts.lt(len(eligible)).sum()),
        "zero_order_store_nights_by_city": {
            city: int(value)
            for city, value in empty.join(stores.set_index("store_id").city, on="store_id").groupby("city").empty.sum().items()
        },
        **counts(
            raw_delivered_night_rows_at_disabled_stores=disabled_deliveries.in_post_launch_study & disabled_deliveries.is_test.eq("False"),
            raw_test_delivered_night_rows_at_disabled_stores=disabled_deliveries.in_post_launch_study & disabled_deliveries.is_test.eq("True"),
            raw_prelaunch_delivered_night_rows_at_disabled_stores=disabled_deliveries.local.lt(LAUNCH) & disabled_deliveries.is_test.eq("False"),
            raw_delivered_night_rows_at_unknown_stores=~nights.store_id.isin(stores.store_id),
        ),
    }


def profile_orders(raw, customers, stores, riders):
    family, local, rollover = parse_times(raw.created_at)
    post_launch, night = classify_window(local)
    city = raw.city.str.strip().str.lower().map(CITIES)
    parsed = raw.assign(
        source_record=raw.index + 2, local=local, post_launch=post_launch, night=night,
        in_post_launch_study=post_launch & local.lt(END), city_canonical=city,
        gmv_cents=amount_cents(raw.gmv), discount_cents=amount_cents(raw.discount),
        fee_cents=amount_cents(raw.delivery_fee),
    )
    expected_source = family.map({"UTC": "legacy_pos", "IST": "app"})
    utc_clock_night = raw.created_at.str.slice(11, 13).isin(("00", "01", "02", "03"))
    outside = local.notna() & (local.lt(START) | local.ge(END))
    dates = local.dt.normalize()
    clock = local.dt.strftime("%H:%M:%S")
    timestamps = {
        "raw_formats": tally(family),
        "source_by_format": pd.crosstab(raw.source_system, family).to_dict(orient="index"),
        "raw_ist_ranges_by_status": {status: bounds(local.loc[raw.status.eq(status)]) for status in STATUSES},
        "raw_distinct_ist_dates": int(dates.nunique()),
        "raw_distinct_placement_ist_dates": int(dates.loc[raw.status.isin(("DELIVERED", "CANCELLED"))].nunique()),
        "first_expected_ist_date": str(START.date()),
        "end_exclusive_ist": str(END),
        "dates_outside_placement_window": tally(dates.loc[outside].dt.strftime("%Y-%m-%d")),
        "outside_placement_window_by_status": tally(raw.loc[outside, "status"]),
        "ist_midnights_by_status": tally(raw.loc[clock.eq("00:00:00"), "status"]),
        "launch_ist": str(LAUNCH),
        "launch_utc": (LAUNCH - IST_OFFSET).isoformat() + "Z",
        **counts(
            parse_failures=local.isna() & raw.created_at.ne(""),
            source_format_mismatches=expected_source.notna() & raw.source_system.ne(expected_source),
            utc_ist_date_rollovers=rollover,
            utc_night_classification_changes=family.eq("UTC") & local.notna() & utc_clock_night.ne(night),
            exact_local_launch_boundary=local.eq(LAUNCH),
            exact_local_night_start=clock.eq("00:00:00"),
            exact_local_night_end=clock.eq("04:00:00"),
            placement_rows_outside_window=outside & raw.status.isin(("DELIVERED", "CANCELLED")),
            refund_events_outside_placement_window=outside & raw.status.eq("REFUNDED"),
        ),
    }
    categorical = {
        "status": STATUSES, "source_system": ("app", "legacy_pos"), "is_test": ("True", "False"),
        "promo_code": ("", "NIGHT15", "SAVE15"),
    }
    raw_quality = {
        "rows": len(raw),
        "missing_by_column": counts(**{name: raw[name].str.strip().eq("") for name in raw}),
        "category_counts": {name: tally(raw[name]) for name in (*categorical, "city")},
        "invalid_categories": counts(**{name: ~raw[name].isin(domain) for name, domain in categorical.items()}),
        "duplicates": duplicate_audit(raw, local, city),
        "city_flags": counts(
            noncanonical_raw_city=city.notna() & raw.city.ne(city),
            surrounding_whitespace=raw.city.str.strip().ne(raw.city),
            unrecognized_city=city.isna(),
        ),
        "tests_by_status": tally(raw.loc[raw.is_test.eq("True"), "status"]),
        "id_pattern_mismatches": counts(
            refund=raw.status.eq("REFUNDED") & refund_parent_keys(raw.order_id).isna(),
            test=raw.is_test.eq("True") & ~raw.order_id.str.fullmatch(r"T[0-9]{7}"),
            non_test_placement=raw.is_test.eq("False") & raw.status.isin(("DELIVERED", "CANCELLED"))
            & ~raw.order_id.str.fullmatch(r"O[0-9]{7}"),
        ),
    }
    references = {}
    for frame, key in ((customers, "customer_id"), (stores, "store_id"), (riders, "rider_id")):
        unknown = raw[key].ne("") & ~raw[key].isin(frame[key])
        dimension_city = raw[key].map(frame.drop_duplicates(key).set_index(key).city)
        sizes = raw[key].map(frame[key].value_counts()).fillna(0)
        references[key] = {
            "dimension_key": key_audit(frame, key),
            **counts(unknown_rows=unknown, unknown_non_test_rows=unknown & raw.is_test.ne("True"),
                     blank_rows=raw[key].eq(""), normalized_city_mismatches=dimension_city.notna() & city.ne(dimension_city)),
            "distinct_unknown_ids": int(raw.loc[unknown, key].nunique()),
            "unknown_test_rows_by_status": tally(raw.loc[unknown & raw.is_test.eq("True"), "status"]),
            "left_join_rows": int(sizes.clip(lower=1).sum()),
        }
    raw_quality["references"] = references
    delivered = raw.status.eq("DELIVERED")
    refunded = raw.status.eq("REFUNDED")
    placement = raw.status.isin(("DELIVERED", "CANCELLED"))
    promised = pd.to_numeric(raw.promised_minutes, errors="coerce")
    duration = pd.to_numeric(raw.delivered_minutes, errors="coerce")
    raw_quality["durations"] = {
        **counts(
            invalid_promised_text=~raw.promised_minutes.str.fullmatch(r"[0-9]+"),
            invalid_delivered_text=raw.delivered_minutes.ne("") & ~raw.delivered_minutes.str.fullmatch(r"[0-9]+(?:\.[0-9]+)?"),
            nonpositive_promised=promised.le(0),
            nonpositive_delivered=duration.le(0),
            missing_delivered_duration=delivered & duration.isna(),
            populated_non_delivered_duration=~delivered & duration.notna(),
            delivered_over_120_minutes=delivered & duration.gt(120),
            delivered_over_three_times_promise=delivered & duration.gt(3 * promised),
        ),
        "promised_range_minutes": bounds(promised),
        "delivered_range_minutes": bounds(duration),
    }
    gmv, discount, fee = parsed.gmv_cents, parsed.discount_cents, parsed.fee_cents
    excess_discount = placement & discount.gt(gmv)
    raw_quality["financial"] = {
        **counts(
            invalid_or_missing_gmv=gmv.isna(),
            invalid_or_missing_discount=discount.isna(),
            invalid_or_missing_delivery_fee=fee.isna(),
            negative_gmv=gmv.lt(0),
            negative_or_zero_placement_gmv=placement & gmv.le(0),
            nonnegative_refund_gmv=refunded & gmv.ge(0),
            negative_discount=discount.lt(0),
            negative_delivery_fee=fee.lt(0),
            discount_exceeds_placement_gmv=excess_discount,
            non_test_discount_exceeds_gmv=excess_discount & raw.is_test.eq("False"),
            discount_equals_placement_gmv=placement & discount.eq(gmv),
            nonzero_discount_without_code=placement & discount.gt(0) & raw.promo_code.eq(""),
            code_with_zero_discount=placement & discount.eq(0) & raw.promo_code.ne(""),
            fee_outside_observed_schedule=placement & ~fee.isin((0, 1500, 2500)),
            refund_nonzero_discount_or_fee=refunded & (discount.ne(0) | fee.ne(0)),
        ),
        "gmv_range_inr": bounds(gmv / 100),
        "discount_range_inr": bounds(discount / 100),
        "fee_range_inr": bounds(fee / 100),
        "discount_exceeds_gmv_details": {
            "distinct_ids": int(raw.loc[excess_discount, "order_id"].nunique()),
            "by_status": tally(raw.loc[excess_discount, "status"]),
            "by_promo": tally(raw.loc[excess_discount, "promo_code"]),
            "gmv_inr": bounds(gmv.loc[excess_discount] / 100),
            "discount_inr": bounds(discount.loc[excess_discount] / 100),
        },
        "placement_fee_counts_inr": tally(raw.loc[placement, "delivery_fee"]),
        "placement_promo_and_fee_counts": pd.crosstab(raw.loc[placement, "promo_code"], raw.loc[placement, "delivery_fee"]).to_dict(orient="index"),
    }
    return parsed, raw_quality, timestamps


def audit(root):
    hashes = verify_inputs(root)
    dataset = root / DATASET
    tables = {
        name: pd.read_csv(dataset / (name + ".csv"), dtype=str, keep_default_na=False, encoding="utf-8")
        for name in ("orders", "customers", "stores", "riders", "experiment_assignment", "cost_rider_by_hour")
    }
    raw = tables["orders"]
    orders, raw_quality, timestamps = profile_orders(raw, tables["customers"], tables["stores"], tables["riders"])
    costs = json.loads((dataset / "cost_sheet.json").read_text(encoding="utf-8"))
    results = {
        "raw_orders": raw_quality,
        "timestamps": timestamps,
        "refunds": audit_refunds(orders, raw.duplicated()),
        "experiment": audit_experiment(orders, tables["experiment_assignment"], tables["customers"]),
        "store_costs": audit_store_costs(orders, tables["stores"], tables["riders"], tables["cost_rider_by_hour"], costs),
    }
    if verify_inputs(root) != hashes:
        raise ValueError("Supplied input hashes changed during the audit")
    results["integrity"] = {"all_hashes_match_phase_0": True, "original_sha256": hashes}
    return results


def summary_rows(report):
    relevant = ("raw_orders", "timestamps", "refunds", "experiment", "store_costs", "integrity")

    def leaves(section, prefix, value):
        if isinstance(value, dict):
            for key, child in value.items():
                yield from leaves(section, (*prefix, key), child)
        elif not isinstance(value, (list, bool)):
            yield section, ".".join(prefix), value

    for section in relevant:
        yield from leaves(section, (), report[section])


def markdown(report):
    raw = report["raw_orders"]
    dup = raw["duplicates"]
    time = report["timestamps"]
    refund = report["refunds"]
    exp = report["experiment"]
    store = report["store_costs"]
    statuses = raw["category_counts"]["status"]
    ref_join = refund["join_fanout"]
    financial = raw["financial"]
    duration = raw["durations"]
    launch_matrix = refund["launch_matrix_parent_by_refund_distinct_ids"]
    sections = [
        "# Raw data quality audit",
        "P1 audit on the immutable v1.1 inputs. Run `python scripts/audit_data_quality.py` from the workspace. "
        "The JSON contains all checks, source distributions, row-level refund examples and original hashes. "
        "The CSV provides scalar metrics for review. See the [cleaning policy](../docs/CLEANING_POLICY.md) for proposed actions.",
        "## Raw order quality",
        f"- {raw['rows']:,} raw rows. Status counts are {statuses['DELIVERED']:,} delivered, {statuses['CANCELLED']:,} canceled and {statuses['REFUNDED']:,} refunded.",
        f"- {dup['repeated_keys']:,} repeated identifiers cover {dup['repeated_key_rows']:,} rows. "
        f"There are {dup['exact_surplus_rows']:,} surplus exact copies and {dup['nonidentical_surplus_rows']:,} surplus nonidentical representations. "
        f"{dup['nonidentical_ids']:,} IDs differ in raw fields and {dup['unresolved_ids_after_normalization']:,} still conflict after IST and city normalization.",
        f"- {raw['city_flags']['noncanonical_raw_city']:,} order city labels need canonical spelling. "
        f"{raw['references']['customer_id']['unknown_rows']:,} customer references are unmatched, all on test rows. Store and rider reference details are in the JSON.",
        f"- Blank promo codes appear on {raw['missing_by_column']['promo_code']:,} rows. Missing actual delivery minutes affect "
        f"{raw['missing_by_column']['delivered_minutes']:,} rows, with {duration['missing_delivered_duration']:,} blanks on delivered rows.",
        f"- The exploratory duration flags found {duration['delivered_over_120_minutes']:,} delivered rows over 120 minutes and "
        f"{duration['delivered_over_three_times_promise']:,} over three times promise. These thresholds are investigative.",
        f"- All {financial['negative_gmv']:,} negative GMV rows are refund events in this extract. "
        f"{financial['discount_exceeds_placement_gmv']:,} placement rows have discounts exceeding GMV, "
        f"including {financial['non_test_discount_exceeds_gmv']:,} non-test rows. "
        "Fee and promo combinations are reported as observations because the source has no complete promo or fee policy.",
        "## Timestamp and store cost checks",
        f"- Raw timestamp format counts are {time['raw_formats'].get('UTC', 0):,} UTC and {time['raw_formats'].get('IST', 0):,} IST. "
        f"There are {time['parse_failures']:,} parse failures, {time['source_format_mismatches']:,} source-format mismatches and "
        f"{time['utc_ist_date_rollovers']:,} UTC-to-IST date rollovers.",
        f"- Launch is {time['launch_ist']} IST ({time['launch_utc']}). Night uses `[00:00, 04:00)` local placement time. "
        f"{time['placement_rows_outside_window']:,} placement rows and {time['refund_events_outside_placement_window']:,} refund events fall outside the 16-week placement period.",
        f"- {store['night_enabled_stores']:,} out of {store['store_key']['rows']:,} stores are enabled. "
        f"{store['eligible_nights']:,} operating dates, from {store['calendar_start']} through {store['calendar_end_inclusive']}, "
        f"produce {store['eligible_store_nights']:,} eligible store-nights, including {store['zero_order_eligible_store_nights']:,} with zero observed eligible orders. "
        f"Disabled stores have {store['raw_delivered_night_rows_at_disabled_stores']:,} qualifying raw delivered rows.",
        f"- The rider lookup has {store['rider_hour_key']['distinct_keys']} distinct hours and {len(store['missing_hours'])} missing hours. "
        f"Packaging is ₹{store['cost_sheet']['packaging_cost_per_order']:g} per order and fixed night cost is "
        f"₹{store['cost_sheet']['night_store_cost_per_store_per_night_inr']:,.0f} per eligible store-night, including empty nights.",
        "## Refund reconciliation and join grain",
        f"- {refund['raw_rows']:,} raw refund rows represent {refund['distinct_ids']:,} distinct refund IDs. "
        f"{refund['duplicate_surplus_rows']:,} surplus rows comprise {refund['exact_surplus_rows']:,} exact and "
        f"{refund['nonidentical_surplus_rows']:,} nonidentical copies. Literal delivered ID matches total {refund['literal_matches_to_delivered_rows']:,}.",
        f"- A terminal `-R` maps {refund['matched_distinct_ids']:,} distinct refund IDs to delivered parents in this extract, "
        f"with {refund['unmatched_distinct_ids']:,} unmatched and {refund['linked_to_non_delivered']:,} mapped to non-delivered statuses. "
        f"{refund['parents_with_multiple_distinct_refund_ids']:,} parents have multiple distinct refund IDs. "
        f"{refund['parents_with_aggregate_refunds_above_gmv']:,} parents have distinct refund amounts totaling more than their GMV.",
        f"- Parent and event launch groups (distinct IDs) have {launch_matrix['before']['before']:,} before/before, "
        f"{launch_matrix['before']['on_or_after']:,} before/on-or-after, "
        f"{launch_matrix['on_or_after']['before']:,} on-or-after/before and {launch_matrix['on_or_after']['on_or_after']:,} on-or-after/on-or-after. "
        f"Lag bounds are {refund['lag_seconds']['min']}–{refund['lag_seconds']['max']} seconds. Pair field mismatch counts are in the JSON.",
        f"- Joining raw refund rows to raw parent rows by the suffix-derived key would yield {ref_join['unchecked_raw_inner_join_rows']:,} rows, "
        f"including {ref_join['extra_rows_from_repeated_parent_ids']:,} extra rows from repeated parent IDs. "
        "Customer, store and rider dimension joins preserve row grain. Confirm the assignment key remains unique before joining.",
        "## Experiment integrity",
        f"- {exp['rows']:,} assignment rows comprise {exp['arm_counts']['free_delivery']:,} free-delivery and "
        f"{exp['arm_counts']['control']:,} control users. There are {exp['repeated_keys']:,} repeated assignment keys and "
        f"{exp['customers_without_assignment']:,} customers without assignment. The supplied assignment date is {next(iter(exp['assignment_dates']))} at date precision.",
        f"- Assigned users with no raw order event total {sum(arm['assigned_users_without_any_raw_event'] for arm in exp['by_arm'].values()):,}. "
        f"The fee checks observed {exp['by_arm']['control']['raw_zero_fee_night_delivered_rows']:,} zero-fee control night rows and "
        f"{exp['by_arm']['free_delivery']['raw_positive_fee_night_delivered_rows']:,} positive-fee treatment night rows after launch. "
        "These checks use recorded fees. The source has no exposure log or complete fee rules.",
        "## Integrity and scope",
        f"Verified all {len(report['integrity']['original_sha256'])} supplied SHA-256 hashes against Phase 0 before and after the audit. "
        "No cleaned dataset or business metrics were produced. Refund contribution treatment remains open.",
    ]
    paragraphs = []
    for line in sections:
        if paragraphs and (not line.startswith("- ") or not paragraphs[-1].startswith("- ")):
            paragraphs.append("")
        paragraphs.append(line)
    return "\n".join(paragraphs) + "\n"


def write_reports(report, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "data_quality_audit.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output / "DATA_QUALITY_AUDIT.md").write_text(markdown(report), encoding="utf-8")
    with (output / "data_quality_summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("section", "metric", "value"))
        writer.writerows(summary_rows(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "reports")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if output == ROOT / DATASET or (ROOT / DATASET) in output.parents:
        parser.error("Report output must be outside the source dataset directory")
    result = audit(ROOT)
    write_reports(result, output)
    print(f"Audited {result['raw_orders']['rows']:,} raw orders. Verified 11 input hashes. Wrote 3 reports.")


if __name__ == "__main__":
    main()
