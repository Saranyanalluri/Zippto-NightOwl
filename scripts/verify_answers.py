"""P5 numerical reviewer. Calculate from original files before opening production reports."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from pathlib import Path
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
DATASET = "zippto_night_owl_v1.1"
IST = timezone(timedelta(hours=5, minutes=30))
START = datetime(2026, 8, 3, tzinfo=IST)
LAUNCH = datetime(2026, 9, 28, tzinfo=IST)
END = START + timedelta(weeks=16)
NIGHT_END = time(4)
ZERO = Decimal(0)
CITIES = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "blr": "Bengaluru",
    "bombay": "Mumbai", "mumbai": "Mumbai", "gurgaon": "Gurugram",
    "gurugram": "Gurugram", "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}
STAGES = ("exact_duplicate", "equivalent_duplicate", "test_excluded", "delivered", "cancelled", "refund")
ARMS = ("free_delivery", "control")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def records(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream, strict=True)
        for row in reader:
            require(None not in row and None not in row.values(), f"Malformed CSV row in {path.name}")
            yield row


def keyed(rows, field_name):
    result = {}
    for row in rows:
        key = row[field_name]
        require(key and key not in result, f"Blank or repeated {field_name}: {key}")
        result[key] = row
    return result


def source_hashes(root):
    text = (root / "docs/DATASET_INVENTORY.md").read_text(encoding="utf-8")
    expected = dict(re.findall(r"^\| ([^|]+) \| \x60([0-9a-f]{64})\x60 \|$", text, re.M))
    paths = {p.name: p for p in (root / DATASET).iterdir() if p.is_file()}
    paths.update({name: root / name for name in ("Core requirements.txt", "The 12 business questions.txt")})
    require(paths.keys() == expected.keys(), "Source files or SHA-256 inventory entries differ")
    actual = {}
    for name, path in sorted(paths.items()):
        with path.open("rb") as stream:
            actual[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, "Original source SHA-256 mismatch")
    return actual


def parsed_time(value, source):
    """Interpret the source format, retaining timezone awareness until local conversion."""
    event_time = datetime.fromisoformat(value)
    if source == "legacy_pos" and value.endswith("Z") and event_time.tzinfo == timezone.utc:
        return event_time.astimezone(IST), "UTC"
    if source == "app" and event_time.tzinfo is None and " " in value:
        return event_time.replace(tzinfo=IST), "IST"
    raise ValueError(f"Unexpected source timestamp combination: {source}, {value}")


def amount(value):
    number = Decimal(value)
    require(number.is_finite() and number == number.quantize(Decimal(".01")), f"Invalid recorded currency: {value}")
    return number


def units(value, scale=2):
    exact = Decimal(value).scaleb(scale)
    require(exact.is_finite() and exact == exact.to_integral_value(), f"Unexpected financial precision: {value}")
    return int(exact)


@dataclass(frozen=True, slots=True)
class Event:
    order_id: str
    customer: str
    store: str
    rider: str
    city: str
    timestamp: datetime
    status: str
    gross: Decimal
    discount: Decimal
    fee: Decimal
    promo: str
    promise: Decimal | None
    duration: Decimal | None
    test: bool


@dataclass
class RawEvents:
    canonical: dict = field(default_factory=dict)
    timezone_counts: Counter = field(default_factory=Counter)
    disposition: Counter = field(default_factory=Counter)
    raw_counts_by_id: Counter = field(default_factory=Counter)
    refund_rows: int = 0
    money_by_disposition: dict = field(default_factory=lambda: defaultdict(Counter))


def ingest_orders(rows, stores):
    result = RawEvents()
    originals = set()
    for row in rows:
        when, zone = parsed_time(row["created_at"], row["source_system"])
        result.timezone_counts[zone] += 1
        order_id = row["order_id"]
        result.raw_counts_by_id[order_id] += 1
        result.refund_rows += row["status"] == "REFUNDED"
        gross, discount, fee = (amount(row[name]) for name in ("gmv", "discount", "delivery_fee"))
        # Store a lossless textual representation of the tuple rather than retaining
        # hundreds of thousands of separate strings in the all-field duplicate set.
        original = repr(tuple(row.values()))
        if original in originals:
            stage = "exact_duplicate"
        else:
            originals.add(original)
            store = stores.get(row["store_id"])
            city = CITIES.get(row["city"].strip().casefold())
            require(store is not None and city == store["city"], f"Order city disagrees with store: {order_id}")
            require(order_id and row["is_test"] in ("True", "False"), f"Invalid ID or test flag: {order_id}")
            event = Event(
                order_id, row["customer_id"], row["store_id"], row["rider_id"], city, when, row["status"],
                gross, discount, fee, row["promo_code"],
                Decimal(row["promised_minutes"]) if row["promised_minutes"] else None,
                Decimal(row["delivered_minutes"]) if row["delivered_minutes"] else None,
                row["is_test"] == "True",
            )
            if order_id in result.canonical:
                require(event == result.canonical[order_id], f"Material duplicate conflict for {order_id}")
                stage = "equivalent_duplicate"
            else:
                result.canonical[order_id] = event
                categories = {"DELIVERED": "delivered", "CANCELLED": "cancelled", "REFUNDED": "refund"}
                require(event.status in categories, f"Unknown status for {order_id}")
                stage = "test_excluded" if event.test else categories[event.status]
        result.disposition[stage] += 1
        for key, value in (("gmv_paise", gross), ("discount_paise", discount), ("delivery_fee_paise", fee)):
            result.money_by_disposition[stage][key] += units(value)
    return result


def night(event):
    return event.timestamp.time() < NIGHT_END


@dataclass
class Economy:
    orders: int = 0
    on_time: int = 0
    gross: Decimal = ZERO
    discounts: Decimal = ZERO
    fees: Decimal = ZERO
    refunds: Decimal = ZERO
    merchandise: Decimal = ZERO
    rider: Decimal = ZERO
    packaging: Decimal = ZERO
    fixed: Decimal = ZERO

    @property
    def before(self):
        return self.merchandise + self.fees - self.rider - self.packaging

    def add(self, event, refund, percent, rider, packaging):
        self.orders += 1
        self.on_time += event.duration <= event.promise
        self.gross += event.gross
        self.discounts += event.discount
        self.fees += event.fee
        self.refunds += refund
        self.merchandise += percent * (event.gross - event.discount)
        self.rider += rider
        self.packaging += packaging

    def amounts(self):
        return {
            "order_count": self.orders, "gmv_paise": units(self.gross), "discount_paise": units(self.discounts),
            "delivery_fee_paise": units(self.fees), "refunded_gmv_paise": units(self.refunds),
            "net_gmv_paise": units(self.gross - self.refunds), "merchandise_revenue_q4": units(self.merchandise, 4),
            "rider_cost_paise": units(self.rider), "packaging_cost_paise": units(self.packaging),
            "variable_cost_paise": units(self.rider + self.packaging), "fixed_cost_paise": units(self.fixed),
            "primary_refund_adjustment_q4": 0, "primary_net_revenue_q4": units(self.merchandise + self.fees, 4),
            "primary_contribution_before_fixed_q4": units(self.before, 4),
            "primary_contribution_after_fixed_q4": units(self.before - self.fixed, 4),
        }


def answer(label, numerator, denominator=None, *, multiplier=1, divisor=1, places=0, **details):
    value = None if denominator == 0 else Fraction(numerator * multiplier, (denominator or 1) * divisor)
    display = "undefined"
    if value is not None:
        with localcontext() as ctx:
            ctx.prec = 60
            rounded = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(
                Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
            )
        display = format(rounded, f",.{places}f")
    return {
        "label": label, "numerator": numerator, "denominator": denominator, "details": details,
        "exact_answer": None if value is None else {"numerator": value.numerator, "denominator": value.denominator},
        "display_answer": display,
    }


def calculate(raw, stores, customers, riders, assignments, rates, sheet):
    percent = Decimal(sheet["gross_margin_on_goods"])
    packaging = Decimal(sheet["packaging_cost_per_order"])
    nightly_cost = Decimal(sheet["night_store_cost_per_store_per_night_inr"])
    require(set(rates) == set(range(24)), "Incomplete rider hour schedule")
    require(set(customers) == set(assignments) and set(assignments.values()) == set(ARMS),
            "Incomplete or unexpected experiment assignments")
    clean = [row for row in raw.canonical.values() if not row.test]
    require(all(row.customer in customers and row.rider in riders for row in clean), "Unresolved non-test reference")
    delivered = {row.order_id: row for row in clean if row.status == "DELIVERED"}
    refunds = [row for row in clean if row.status == "REFUNDED"]
    refund_by_parent = Counter()
    parent_events = Counter()
    timing = defaultdict(Counter)
    pairs_before_deduplication = 0
    literal_links = 0
    for row in refunds:
        key = row.order_id.removesuffix("-R")
        literal_links += row.order_id in delivered
        parent = delivered.get(key)
        require(key != row.order_id and parent is not None, f"Missing delivered refund parent for {row.order_id}")
        require((row.customer, row.store, row.rider, row.city) == (parent.customer, parent.store, parent.rider, parent.city),
                f"Refund metadata disagrees for {row.order_id}")
        require(row.gross < ZERO and row.discount == row.fee == ZERO and row.timestamp >= parent.timestamp,
                f"Invalid refund amount, fees or timing: {row.order_id}")
        magnitude = -row.gross
        refund_by_parent[key] += magnitude
        parent_events[key] += 1
        pairs_before_deduplication += raw.raw_counts_by_id[row.order_id] * raw.raw_counts_by_id[key]
        parent_qualifies = LAUNCH <= parent.timestamp < END
        event_in_window = LAUNCH <= row.timestamp < END
        scopes = {
            "parent_post_launch_all_supplied": parent_qualifies,
            "parent_post_launch_events_before_end": parent_qualifies and row.timestamp < END,
            "prelaunch_parent_with_post_launch_event": parent.timestamp < LAUNCH <= row.timestamp,
            "event_post_launch_before_end_any_parent": event_in_window,
            "event_on_or_after_end_any_parent": row.timestamp >= END,
        }
        for label, applies in scopes.items():
            if applies:
                timing[label]["events"] += 1
                timing[label]["refunded_gmv_paise"] += units(magnitude)
    require(all(total <= delivered[key].gross for key, total in refund_by_parent.items()), "Aggregate refunds exceed parent GMV")

    all_delivered = Economy()
    bands = {"night": Economy(), "day": Economy()}
    city_gross, city_refunds = Counter(), Counter()
    night_cities = defaultdict(Economy)
    night_customers = Counter()
    eligible = {
        (store_id, (LAUNCH + timedelta(days=offset)).date())
        for store_id, store in stores.items() if store["night_enabled"] == "True"
        for offset in range((END - LAUNCH).days)
    }
    visited = set()
    for row in delivered.values():
        require(START <= row.timestamp < END, f"Delivered placement outside study: {row.order_id}")
        require(row.promise is not None and row.duration is not None and row.promise > 0 and row.duration > 0,
                f"Invalid canonical delivered duration: {row.order_id}")
        require(row.gross > 0 and ZERO <= row.discount <= row.gross and row.fee >= ZERO,
                f"Invalid canonical delivered amounts: {row.order_id}")
        arguments = (row, refund_by_parent[row.order_id], percent, rates[row.timestamp.hour], packaging)
        all_delivered.add(*arguments)
        if row.timestamp < LAUNCH:
            continue
        city_gross[row.city] += row.gross
        city_refunds[row.city] += refund_by_parent[row.order_id]
        if night(row):
            bands["night"].add(*arguments)
            night_cities[row.city].add(*arguments)
            night_customers[row.customer] += 1
            visited.add((row.store, row.timestamp.date()))
        else:
            bands["day"].add(*arguments)
    require(visited <= eligible, "Night orders outside the independent store-night calendar")
    for store_id, _ in eligible:
        night_cities[stores[store_id]["city"]].fixed += nightly_cost
    all_delivered.fixed = bands["night"].fixed = nightly_cost * len(eligible)
    total_launch_orders = sum(metrics.orders for metrics in bands.values())

    net_by_city = {city: gmv - city_refunds[city] for city, gmv in city_gross.items()}
    net_ranks = {value: rank for rank, value in enumerate(sorted(set(net_by_city.values()), reverse=True), 1)}
    city_rates = {
        city: None if not metrics.orders else Fraction(units(metrics.before - metrics.fixed, 4), metrics.orders)
        for city, metrics in night_cities.items()
    }
    margin_ranks = {value: rank for rank, value in enumerate(sorted(set(city_rates.values()) - {None}), 1)}
    if None in city_rates.values():
        margin_ranks[None] = len(margin_ranks) + 1
    arm_user_counts = Counter(assignments.values())
    arm_order_counts = Counter()
    for customer, order_count in night_customers.items():
        arm_order_counts[assignments[customer]] += order_count
    treated_users, control_users = (arm_user_counts[arm] for arm in ARMS)
    treated_orders, control_orders = (arm_order_counts[arm] for arm in ARMS)

    answers = {
        1: [answer("all 16 weeks", all_delivered.orders)],
        2: [answer(city, units(net_by_city[city]), divisor=100, places=2, city_rank=net_ranks[net_by_city[city]],
                   gross_gmv_paise=units(city_gross[city]), refunded_gmv_paise=units(city_refunds[city]))
            for city in sorted(net_by_city, key=lambda c: (net_ranks[net_by_city[c]], c))],
        3: [answer(band, m.orders, total_launch_orders, multiplier=100, places=2) for band, m in bands.items()],
        4: [answer(band, units(m.gross), m.orders, divisor=100, places=2) for band, m in bands.items() if m.orders],
        5: [answer(band, m.on_time, m.orders, multiplier=100, places=2, delivered_orders=m.orders, missing_duration_orders=0)
            for band, m in bands.items() if m.orders],
        6: [answer(band, units(m.before - m.fixed, 4), m.orders, divisor=10000, places=2,
                   before_fixed_q4=units(m.before, 4), fixed_cost_paise=units(m.fixed))
            for band, m in bands.items() if m.orders or m.fixed],
        7: [answer(city, units(night_cities[city].before - night_cities[city].fixed, 4), night_cities[city].orders,
                   divisor=10000, places=2, city_rank=margin_ranks[city_rates[city]],
                   is_worst_city=int(city_rates[city] is not None and margin_ranks[city_rates[city]] == 1 and city_rates[city] < 0),
                   before_fixed_q4=units(night_cities[city].before, 4), fixed_cost_paise=units(night_cities[city].fixed))
            for city in sorted(city_rates, key=lambda c: (margin_ranks[city_rates[c]], c))],
        8: [answer("night customers", sum(count >= 2 for count in night_customers.values()), len(night_customers),
                   multiplier=100, places=2)],
        9: [answer(band, units(m.refunds), units(m.gross), multiplier=100, places=2)
            for band, m in bands.items() if m.orders],
        10: [answer("duplicate rows removed", raw.disposition["exact_duplicate"] + raw.disposition["equivalent_duplicate"],
                    exact_surplus_rows=raw.disposition["exact_duplicate"], equivalent_surplus_rows=raw.disposition["equivalent_duplicate"])],
        11: [answer("raw UTC rows", raw.timezone_counts["UTC"], raw_population_rows=sum(raw.timezone_counts.values()))],
        12: [answer(arm, arm_order_counts[arm], arm_user_counts[arm], places=4) for arm in ARMS] + [
            answer("relative lift", treated_orders * control_users - control_orders * treated_users,
                   control_orders * treated_users, multiplier=100, places=2)],
    }
    return {
        "answers": answers, "all_placements": all_delivered.amounts(),
        "post_launch": {band: metrics.amounts() for band, metrics in bands.items()},
        "waterfall": {stage: raw.disposition[stage] for stage in STAGES}, "raw_timezones": dict(raw.timezone_counts),
        "money_by_disposition": {stage: dict(raw.money_by_disposition[stage]) for stage in STAGES},
        "store_nights": {"eligible": len(eligible), "empty": len(eligible - visited)},
        "arm_users": dict(arm_user_counts), "refund_timing": dict(timing), "refunds": {
            "raw_rows": raw.refund_rows, "distinct_ids": len(refunds), "literal_matches_to_delivered_rows": literal_links,
            "matched_distinct_parent_ids": len(parent_events), "unchecked_raw_inner_join_rows": pairs_before_deduplication,
            "parents_with_multiple_distinct_refund_ids": sum(count > 1 for count in parent_events.values()),
        },
    }


def reconstruct(dataset):
    stores = keyed(records(dataset / "stores.csv"), "store_id")
    customers = keyed(records(dataset / "customers.csv"), "customer_id")
    riders = keyed(records(dataset / "riders.csv"), "rider_id")
    assignments = keyed(records(dataset / "experiment_assignment.csv"), "customer_id")
    require(all(row["assigned_at"] == LAUNCH.date().isoformat() for row in assignments.values()),
            "Assignment date differs from launch date")
    rates = {int(hour): amount(row["rider_cost_per_order"])
             for hour, row in keyed(records(dataset / "cost_rider_by_hour.csv"), "hour").items()}
    sheet = json.loads((dataset / "cost_sheet.json").read_text(encoding="utf-8"), parse_float=Decimal)
    raw = ingest_orders(records(dataset / "orders.csv"), stores)
    return calculate(raw, stores, customers, riders, {key: row["experiment_group"] for key, row in assignments.items()}, rates, sheet)


def compare_answers(reference, observed):
    rows = []
    for question in sorted(set(reference) | set(observed)):
        left = {row["label"]: row for row in reference.get(question, ())}
        right = {row["label"]: row for row in observed.get(question, ())}
        for label in (*left, *sorted(set(right) - left.keys())):
            expected, actual = left.get(label), right.get(label)
            if expected is None or actual is None:
                differences = ["unexpected_row" if expected is None else "missing_row"]
            else:
                differences = [field for field, value in expected.items() if actual.get(field) != value or field not in actual]
            rows.append({"question": question, "label": label, "match": not differences,
                         "differences": differences, "reference": expected, "production": actual})
        if len(right) != len(observed.get(question, ())) or list(left) != list(right):
            rows.append({"question": question, "label": "(row order or multiplicity)", "match": False,
                         "differences": ["row_order_or_multiplicity"], "reference": list(left),
                         "production": [row["label"] for row in observed.get(question, ())]})
    return rows


def synthetic_inputs():
    """Exercise adversarial cases absent or uncommon in the actual extract."""
    stores = {
        "m": {"city": "Mumbai", "night_enabled": "True"},
        "h": {"city": "Hyderabad", "night_enabled": "True"},
        "g": {"city": "Gurugram", "night_enabled": "True"},
    }
    assignments = {"T1": ARMS[0], "T2": ARMS[0], "T3": ARMS[0], "C1": ARMS[1], "C2": ARMS[1]}
    riders = {"r"}
    rates = {hour: Decimal(58 if hour < 4 else 42 if hour < 6 or hour >= 22 else 34) for hour in range(24)}
    sheet = {"gross_margin_on_goods": Decimal(".22"), "packaging_cost_per_order": Decimal(7),
             "night_store_cost_per_store_per_night_inr": Decimal(2300)}

    def row(order_id, customer, stamp, gross, **changes):
        return {
            "order_id": order_id, "customer_id": customer, "store_id": "m", "rider_id": "r", "city": "Mumbai",
            "created_at": stamp, "source_system": "legacy_pos" if stamp.endswith("Z") else "app",
            "status": "DELIVERED", "gmv": gross, "discount": "0.03", "delivery_fee": "1.11", "promo_code": "",
            "promised_minutes": "14", "delivered_minutes": "14.0", "is_test": "False", **changes,
        }

    opening = row("O1", "T1", "2026-09-28 00:00:00", "180.17")
    refund = {"status": "REFUNDED", "delivery_fee": "0", "discount": "0", "delivered_minutes": ""}
    first_refund = row("O1-R", "T1", "2026-09-28 06:00:00", "-18.11", **refund)
    orders = [
        opening, opening.copy(),
        {**opening, "city": " Bombay ", "created_at": "2026-09-27T18:30:00Z", "source_system": "legacy_pos"},
        row("O2", "T1", "2026-09-27T21:00:00Z", "71.05", delivered_minutes="14.1"),
        row("O3", "C1", "2026-09-28 03:59:59", "99.28", store_id="h", city="Hyd"),
        row("O4", "C2", "2026-09-28 04:00:00", "250.78", store_id="h", city="Hyderabad"),
        row("O5", "T2", "2026-11-22 23:59:59", "300.25"),
        row("O6", "C2", "2026-09-27 23:59:59", "110.19", store_id="h", city="Hyderabad"),
        row("T1", "T2", "2026-09-28 01:01:00", "1.00", is_test="True"),
        first_refund, first_refund.copy(),
        row("O2-R", "T1", "2026-09-28 08:30:00", "-7.21", **refund),
        row("O5-R", "T2", "2026-11-23 05:59:59", "-30.42", **refund),
        row("O6-R", "C2", "2026-09-28 05:59:59", "-6.37", store_id="h", city="Hyderabad", **refund),
    ]
    return orders, stores, set(assignments), riders, assignments, rates, sheet


def run_mutations():
    rows, stores, customers, riders, assignments, rates, sheet = synthetic_inputs()
    raw = ingest_orders(rows, stores)
    reference = calculate(raw, stores, customers, riders, assignments, rates, sheet)["answers"]
    canonical = [row for row in raw.canonical.values() if row.status == "DELIVERED" and not row.test]
    in_launch = [row for row in canonical if LAUNCH <= row.timestamp < END]
    nights = [row for row in in_launch if night(row)]
    returning = Counter(row.customer for row in nights)
    revenue = next(row for row in reference[6] if row["label"] == "night")
    refund_night = next(row for row in reference[9] if row["label"] == "night")
    aov = next(row for row in reference[4] if row["label"] == "night")
    mumbai = next(row for row in reference[2] if row["label"] == "Mumbai")
    treatment, control = reference[12][:2]
    qualified = {row.order_id for row in nights}
    calendar_cost = units(Decimal(sheet["night_store_cost_per_store_per_night_inr"]))
    # The wrong calculations are intentionally separate from the reference path.
    first_representation = {}
    for row in rows:
        first_representation.setdefault(row["order_id"], row)
    wrong_utc = [datetime.fromisoformat(first_representation[e.order_id]["created_at"].rstrip("Z")).replace(tzinfo=IST)
                 for e in canonical]
    wrong_utc_launch = [stamp for stamp in wrong_utc if LAUNCH <= stamp < END]
    adjusted_live_refunds = sum(-amount(row["gmv"]) for row in rows if row["status"] == "REFUNDED"
                                and row["order_id"].removesuffix("-R") in qualified)
    night_costs = {(row.store, row.timestamp.date()) for row in nights}
    live_treatment = len({uid for uid in returning if assignments[uid] == ARMS[0]})
    raw_refunded_ids = {row["order_id"].removesuffix("-R") for row in rows if row["status"] == "REFUNDED"}
    rounded_contribution = sum(
        ((row.gross - row.discount) * sheet["gross_margin_on_goods"] + row.fee
         - rates[row.timestamp.hour] - sheet["packaging_cost_per_order"]).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        for row in nights
    )
    wrong_event_refunds = sum(
        -e.gross for e in raw.canonical.values()
        if e.status == "REFUNDED" and e.city == "Hyderabad" and LAUNCH <= e.timestamp < END
    )
    hyderabad = next(row for row in reference[2] if row["label"] == "Hyderabad")
    aov_net = sum(units(row.gross) for row in nights) - refund_night["numerator"]
    candidates = [
        ("utc_as_ist", 3, "night", sum(stamp.time() < NIGHT_END for stamp in wrong_utc_launch), len(wrong_utc_launch)),
        ("inclusive_0400", 3, "night", sum(row.timestamp.time() <= NIGHT_END for row in in_launch), len(in_launch)),
        ("exclude_launch_midnight", 3, "night", sum(row.timestamp > LAUNCH for row in nights),
         sum(row.timestamp > LAUNCH for row in in_launch)),
        ("retain_duplicate_rows", 1, "all 16 weeks",
         sum(row["status"] == "DELIVERED" and row["is_test"] == "False" for row in rows), None),
        ("exact_only_dedupe", 10, "duplicate rows removed", len(rows) - len({tuple(row.values()) for row in rows}), None),
        ("include_test_rows", 1, "all 16 weeks", sum(e.status == "DELIVERED" for e in raw.canonical.values()), None),
        ("subtract_refunds_twice", 2, "Mumbai", mumbai["details"]["gross_gmv_paise"] - 2 * mumbai["details"]["refunded_gmv_paise"], None),
        ("refund_join_fanout", 9, "night", units(adjusted_live_refunds), refund_night["denominator"]),
        ("event_time_refund_cohort", 2, "Hyderabad", hyderabad["details"]["gross_gmv_paise"] - units(wrong_event_refunds), None),
        ("refund_cutoff_drops_late_event", 2, "Mumbai",
         mumbai["numerator"] + units(-next(e.gross for e in raw.canonical.values() if e.order_id == "O5-R")), None),
        ("net_gmv_aov", 4, "night", aov_net, aov["denominator"]),
        ("strict_on_time", 5, "night", sum(row.duration < row.promise for row in nights), len(nights)),
        ("fixed_cost_times_order_count", 6, "night",
         revenue["details"]["before_fixed_q4"] - 100 * calendar_cost * len(nights), revenue["denominator"]),
        ("exclude_empty_store_nights", 6, "night",
         revenue["details"]["before_fixed_q4"] - 100 * calendar_cost * len(night_costs), revenue["denominator"]),
        ("purchasing_users_only", 12, ARMS[0], treatment["numerator"], live_treatment),
        ("refunded_order_frequency", 9, "night", sum(row.order_id in raw_refunded_ids for row in nights), len(nights)),
        ("repeat_divided_by_assignments", 8, "night customers", sum(n >= 2 for n in returning.values()), len(assignments)),
        ("rate_difference_as_relative_lift", 12, "relative lift",
         treatment["numerator"] * control["denominator"] - control["numerator"] * treatment["denominator"],
         treatment["denominator"] * control["denominator"]),
        ("round_order_contribution_to_paise", 6, "night",
         units(rounded_contribution, 4) - revenue["details"]["fixed_cost_paise"] * 100, revenue["denominator"]),
    ]
    results = []
    for name, q, label, num, den in candidates:
        baseline = next(row for row in reference[q] if row["label"] == label)
        candidate = {**baseline, "numerator": num, "denominator": den}
        comparison = compare_answers({q: [baseline]}, {q: [candidate]})[0]
        results.append({
            "mutation": name, "question": q, "label": label, "reference_numerator": baseline["numerator"],
            "reference_denominator": baseline["denominator"], "mutant_numerator": num, "mutant_denominator": den,
            "detected": not comparison["match"], "mismatched_fields": ", ".join(comparison["differences"]),
        })
    return results


SQL_REVIEW = {
    "01_delivered_orders.sql": "Counts only the canonical delivered table over the documented half-open 16-week window. Raw test, cancellation, refund and surplus rows stay outside the order grain.",
    "02_city_net_gmv.sql": "Sums gross minus the single parent refund rollup and ranks the exact integer net by canonical city. No event-level join or second subtraction.",
    "03_night_order_share.sql": "Uses the same launch window for both bands. Day is the complement of night. Percentage is 100 times the count ratio.",
    "04_average_order_value.sql": "Gross GMV is divided by delivered placements. Rupee conversion occurs after summation.",
    "05_on_time_delivery.sql": "The inclusive test compares actual tenths with promise times ten. Both durations are required for the denominator. Review confirms zero missing canonical durations in this extract.",
    "06_contribution_margin.sql": "Sums primary variable contribution and independent fixed facts, with paise scaled to q4 once. Zero-order store-night facts have zero denominator weight.",
    "07_worst_city.sql": "Reuses Q6 facts restricted to night, with city aggregation and an undefined ratio for zero orders. Ranks by margin per order, preserving ties. Exact independent rational ranking agrees for the observed cities.",
    "08_night_repeat_rate.sql": "First groups qualifying night deliveries by customer. The denominator is the resulting unique night-customer set.",
    "09_refund_rate.sql": "Divides monetary parent-linked refunds by gross GMV on the same cohort and band. No refunded-order-frequency numerator.",
    "10_duplicate_rows.sql": "Counts exact and normalized-equivalent surplus dispositions only. The separately labeled test exclusion stays outside the count.",
    "11_utc_timestamps.sql": "Reads raw lineage with no filter. Timestamp family is captured before normalization, duplicate removal and test exclusion.",
    "12_experiment_lift.sql": "Counts deliveries per user before left-joining from all assignments. Computes relative lift using the control rate, with exact underlying cross-products.",
}

ASSUMPTIONS = (
    "Night uses [00:00, 04:00) IST. Launch starts at 00:00 IST on 28 September 2026 and the placement window ends before 23 November 2026.",
    "The observed -R suffix is stripped to identify refund parents. All supplied linked refunds follow parent placement, including late events. Cross-launch refunds remain with pre-launch parents.",
    "Q6 and Q7 use the stated 22% goods revenue formula as the primary assumption, with zero separate refund revenue adjustment. Refund funding, an official event cutoff and alternative margin treatments remain open.",
    "A static night-enabled flag determines operating dates. Fixed costs are charged once per eligible store-night irrespective of throughput.",
    "Assignment data is the denominator for Q12. The files have launch-day assignment dates and no intraday exposure or randomization record.",
)

INTERPRETATION = (
    "Negative contribution describes this defined order and cost scope. Total company profitability also includes other operations, revenues and expenses.",
    "Repeat purchasing is a descriptive frequency among night customers. A habit-formation claim would require a causal design and evidence of persistence.",
    "The Q12 lift is a descriptive relative rate difference. Statistical significance and uncertainty require inference beyond this verification.",
    "More orders are a volume outcome. Incremental profitability depends on incremental revenues, costs and displacement of other orders.",
    "Observed city losses describe the recorded operations. Shutting down a city would change demand and avoidable costs, which requires a counterfactual analysis.",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_prior_reports(reference, reports):
    p1 = read_json(reports / "data_quality_audit.json")
    p2 = read_json(reports / "cleaning_reconciliation.json")
    p3 = read_json(reports / "financial_reconciliation.json")
    checks = []

    def check(item, expected, actual):
        checks.append({"item": item, "reference": expected, "production": actual, "match": expected == actual})

    check("P1 raw orders", sum(reference["raw_timezones"].values()), p1["raw_orders"]["rows"])
    check("P1 raw timezone counts", reference["raw_timezones"], p1["timestamps"]["raw_formats"])
    for name, key in (("exact_duplicate", "exact_surplus_rows"), ("equivalent_duplicate", "nonidentical_surplus_rows")):
        check(f"P1 duplicate {name}", reference["waterfall"][name], p1["raw_orders"]["duplicates"][key])
    check("P1 experiment arms", reference["arm_users"], p1["experiment"]["arm_counts"])
    for key, value in reference["refunds"].items():
        actual = (p1["refunds"]["join_fanout"][key] if key == "unchecked_raw_inner_join_rows" else p1["refunds"][key])
        check(f"P1 refund {key}", value, actual)
    expected_waterfall = {"raw_input": sum(reference["raw_timezones"].values()), **reference["waterfall"]}
    check("P2 complete disposition waterfall", expected_waterfall, {row["stage"]: row["rows"] for row in p2["waterfall"]})
    check("P2 source financial amounts by disposition", reference["money_by_disposition"], p2["financial_paise"]["by_outcome"])
    raw_totals = {field: sum(values.get(field, 0) for values in reference["money_by_disposition"].values())
                  for field in ("gmv_paise", "discount_paise", "delivery_fee_paise")}
    check("P2 raw financial totals", raw_totals, p2["financial_paise"]["raw_input"])
    check("P2 delivered finance before refund join", reference["money_by_disposition"]["delivered"],
          p2["financial_paise"]["delivered_before_refund_join"])
    check("P2 delivered finance after refund join", reference["money_by_disposition"]["delivered"],
          p2["financial_paise"]["delivered_after_refund_join"])
    check("P2 linked refund event value", reference["all_placements"]["refunded_gmv_paise"], p2["financial_paise"]["refund_event_magnitude"])
    check("P2 delivered refund rollup", reference["all_placements"]["refunded_gmv_paise"], p2["financial_paise"]["delivered_refund_totals"])
    check("P2 calendar population", reference["store_nights"]["eligible"], p2["tables"]["eligible_store_nights"]["rows"])
    check("P2 empty store-nights", reference["store_nights"]["empty"], p2["zero_order_store_nights"])
    check("P2 cross-launch refund events", reference["refund_timing"]["prelaunch_parent_with_post_launch_event"]["events"],
          p2["refunds"]["cross_launch_events"])
    check("P3 calendar population", reference["store_nights"]["eligible"], p3["datasets"]["store_night_financial_ledger"]["rows"])
    check("P3 refund timing amounts and event counts", reference["refund_timing"], p3["refund_timing"])
    for scope, expected, actual in [
        ("all placements", reference["all_placements"], p3["all_placements"]),
        *((band, values, p3["post_launch"][band]) for band, values in reference["post_launch"].items()),
    ]:
        for key, value in expected.items():
            check(f"P3 {scope} {key}", value, actual[key])
    return checks


def read_csv_answers(path):
    observed = defaultdict(list)
    for row in records(path):
        exact = row["exact_answer_numerator"]
        observed[int(row["question_number"])].append({
            "label": row["label"], "numerator": int(row["numerator"]),
            "denominator": int(row["denominator"]) if row["denominator"] else None,
            "details": json.loads(row["details"]), "display_answer": row["display_answer"],
            "exact_answer": {"numerator": int(exact), "denominator": int(row["exact_answer_denominator"])} if exact else None,
        })
    return observed


def review_sql(root, questions):
    review = []
    for filename, notes in SQL_REVIEW.items():
        path = root / "sql" / filename
        number = int(filename[:2])
        question = questions.get(number, {})
        sql = path.read_text(encoding="utf-8").strip()
        matching = question.get("sql_filename") == filename and question.get("sql") == sql
        review.append({
            "question": number, "file": filename, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "matches_published_query": matching, "semantic_review": notes,
        })
    return review


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_report(output, result):
    output.mkdir(parents=True, exist_ok=True)
    (output / "verification_results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_csv(output / "mutation_test_results.csv", result["mutations"])
    comparison_rows = []
    for source, records_for_source in result["answer_comparisons"].items():
        for row in records_for_source:
            values = {"output": source, "question": row["question"], "label": row["label"], "match": row["match"],
                      "differences": ", ".join(row["differences"])}
            for label in ("reference", "production"):
                entry = row[label] if isinstance(row[label], dict) else {}
                for key in ("numerator", "denominator", "display_answer"):
                    values[f"{label}_{key}"] = entry.get(key)
                for key in ("details", "exact_answer"):
                    values[f"{label}_{key}"] = json.dumps(entry.get(key), sort_keys=True)
            comparison_rows.append(values)
    write_csv(output / "answer_comparison.csv", comparison_rows)
    summary = result["summary"]
    lines = [
        "# P5 independent numerical verification", "",
        f"**{result['status'].upper()}** · {summary['matched_questions']}/12 questions, "
        f"{summary['matched_answer_rows']}/{summary['answer_rows']} result rows in each answer format, "
        f"{summary['matched_prior_checks']}/{summary['prior_checks']} supporting checks and "
        f"{summary['detected_mutations']}/{summary['mutations']} detected mutations.", "",
        "Regenerate with `python scripts/verify_answers.py`. Use `--output-dir` to write a comparison copy. "
        "The CLI exits nonzero on a discrepancy, a missed mutation, a changed original hash or a malformed input.", "",
        "## Independence and precision", "",
        "The reviewer parses the original CSVs and cost sheet using the standard library. It preserves timestamp instants with "
        "aware datetimes, resolves canonical city against the original stores and compares normalized events before collapsing key equivalents. "
        "It joins distinct refund events to delivered parents and builds the fixed-cost calendar from the static store flags. "
        "It calculates all reference values before opening P1–P4 comparison reports. The review reads the SQL text for semantics and "
        "checks that all 12 file bodies match the published SQL. The reference uses no production functions, processed datasets or SQL results as inputs.", "",
        "Monetary accumulation uses Decimal rupees with exact conversion to paise and q4. Rates and rankings use exact fractions. "
        "Counts, money, underlying ratios, published display strings and details use exact equality. Display strings follow the documented Decimal half-up rule. "
        "No numerical tolerance is applied.", "",
        "## Answers and SQL semantics", "",
        "| Question | Result | Independently calculated display values | Semantic review |",
        "| --- | --- | --- | --- |",
    ]
    for review in result["sql_review"]:
        number = review["question"]
        values = result["reference"]["answers"][number]
        display = "; ".join(f"{row['label']} {row['display_answer']}" for row in values)
        lines.append(f"| Q{number:02d} | {'Exact match' if number in result['matched_questions'] else 'Mismatch'} | "
                     f"{display} | {review['semantic_review']} |")
    lines.extend([
        "", "Exact operands, rankings, monetary details and both production comparisons are in "
        "[answer_comparison.csv](answer_comparison.csv). The [machine-readable verification](verification_results.json) contains the "
        "supporting P1–P3 reconciliations, source and SQL hashes, and refund timing populations.", "",
        "## Discrepancies", "",
    ])
    if result["blockers"]:
        lines.extend(f"- {blocker}" for blocker in result["blockers"])
    else:
        lines.append("No material discrepancies were found. The published answers and production code required no correction.")
    lines.extend(["", "## Mutation coverage", "",
                  "Each altered result comes from a specific incorrect rule applied to a synthetic raw-order fixture. "
                  "The same exact comparator used for the production comparison must flag the changed operands. "
                  "The [mutation evidence](mutation_test_results.csv) records the expected and changed values.", "",
                  "| Mutation | Question | Result |", "| --- | --- | --- |"])
    lines.extend(f"| {row['mutation']} | Q{row['question']:02d} | {'Detected' if row['detected'] else 'Missed'} |"
                 for row in result["mutations"])
    lines.extend(["", "## Remaining methodological assumptions", ""])
    lines.extend(f"- {item}" for item in ASSUMPTIONS)
    lines.extend(["", "## Business interpretation limits", ""])
    lines.extend(f"- {item}" for item in INTERPRETATION)
    (output / "INDEPENDENT_VERIFICATION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(root=ROOT, output=None):
    root = Path(root).resolve()
    source = root / DATASET
    output = (root / "reports" if output is None else Path(output)).resolve()
    require(output != source and source not in output.parents, "Verification output overlaps original files")
    hashes = source_hashes(root)
    reference = reconstruct(source)
    # Everything below this point is comparison, rather than reference input.
    reports = root / "reports"
    production = read_json(reports / "answer_table.json")
    p4_questions = {entry["number"]: entry for entry in production["questions"]}
    require(len(p4_questions) == len(production["questions"]), "Repeated question in P4 JSON")
    observed_json = {number: entry["results"] for number, entry in p4_questions.items()}
    comparisons = {
        "P4 JSON": compare_answers(reference["answers"], observed_json),
        "P4 CSV": compare_answers(reference["answers"], read_csv_answers(reports / "answer_table.csv")),
    }
    checks = check_prior_reports(reference, reports)
    checks.append({"item": "P4 original SHA-256 manifest", "reference": hashes, "production": production["original_sha256"],
                   "match": hashes == production["original_sha256"]})
    sql_review = review_sql(root, p4_questions)
    mutations = run_mutations()
    blockers = [
        f"{name}, Q{row['question']:02d} {row['label']}: {', '.join(row['differences'])}. "
        f"Reference {row['reference']}. Published {row['production']}."
        for name, rows in comparisons.items() for row in rows if not row["match"]
    ]
    blockers.extend(f"{item['item']}: reference {item['reference']}, published {item['production']}."
                    for item in checks if not item["match"])
    blockers.extend(f"Published query differs from {item['file']}." for item in sql_review if not item["matches_published_query"])
    blockers.extend(f"Mutation escaped detection: {item['mutation']}." for item in mutations if not item["detected"])
    require(source_hashes(root) == hashes, "Original file hashes changed during P5 verification")
    mismatched_questions = {row["question"] for rows in comparisons.values() for row in rows if not row["match"]}
    mismatched_questions.update(item["question"] for item in sql_review if not item["matches_published_query"])
    matched = sorted(set(reference["answers"]) - mismatched_questions)
    result = {
        "status": "failed" if blockers else "passed", "blockers": blockers, "matched_questions": matched,
        "summary": {"matched_questions": len(matched), "answer_rows": sum(map(len, reference["answers"].values())),
                    "matched_answer_rows": min(sum(row["match"] for row in rows) for rows in comparisons.values()),
                    "prior_checks": len(checks), "matched_prior_checks": sum(row["match"] for row in checks),
                    "mutations": len(mutations), "detected_mutations": sum(row["detected"] for row in mutations)},
        "reference": reference, "answer_comparisons": comparisons, "prior_reconciliations": checks, "mutations": mutations,
        "sql_review": sql_review, "original_sha256": hashes, "assumptions": ASSUMPTIONS, "interpretation_limits": INTERPRETATION,
        "numeric_tolerance": "none",
    }
    write_report(output, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Optional verification report destination.")
    args = parser.parse_args(argv)
    started = perf_counter()
    try:
        result = run(ROOT, args.output_dir)
    except (OSError, ValueError, KeyError, csv.Error, ArithmeticError) as exc:
        print(f"P5 verification failed: {exc}")
        return 1
    summary = result["summary"]
    print(f"Verified {summary['matched_questions']}/12 questions and detected "
          f"{summary['detected_mutations']}/{summary['mutations']} mutations in {perf_counter() - started:.2f}s.")
    for blocker in result["blockers"]:
        print(f"Discrepancy: {blocker}")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
