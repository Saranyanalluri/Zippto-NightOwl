"""Exact observed unit economics and deterministic P8 scenario arithmetic."""

from dataclasses import dataclass, fields
from decimal import Decimal
from fractions import Fraction


REFUNDS = ("primary", "goods_margin_refund", "platform_funded_refund", "goods_margin_refund_as_of_end")
D = Decimal
ZERO = D(0)
ONE = D(1)


@dataclass(frozen=True, slots=True)
class Economics:
    orders: int = 0
    gross: int = 0
    refunds: int = 0
    discount: int = 0
    fee: int = 0
    merchandise: int = 0
    rider: int = 0
    packaging: int = 0
    primary: int = 0
    goods_margin_refund: int = 0
    platform_funded_refund: int = 0
    goods_margin_refund_as_of_end: int = 0
    fixed: int = 0
    nights: int = 0

    def __add__(self, other):
        return Economics(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))

    def before(self, interpretation="primary"):
        return getattr(self, interpretation)

    def after(self, interpretation="primary"):
        return self.before(interpretation) - 100 * self.fixed


def total(books):
    return sum(books, Economics())


def divide(numerator, denominator):
    return D(numerator) / D(denominator) if denominator else None


def decimals(value):
    return D(str(value))


def break_even(book, interpretation, margin_rate):
    """Independent integer and rational tests are possible without rounding observed costs."""
    orders = book.orders
    before = book.before(interpretation)
    fixed_q4 = book.fixed * 100
    gap = max(0, fixed_q4 - before)
    unit = divide(before, orders * 10000)
    needed = None
    continuous = None
    if orders and before > 0:
        continuous = D(fixed_q4) * orders / before
        needed = -(-fixed_q4 * orders // before)
    elif before == 0 and fixed_q4 == 0:
        continuous, needed = ZERO, 0
    if needed is not None and before > 0:
        # Test the returned integer by a separate rational comparison.
        yield_per_order = Fraction(before, orders)
        if needed * yield_per_order < fixed_q4 or (needed > 0 and (needed - 1) * yield_per_order >= fixed_q4):
            raise ValueError("Integer break-even failed the minimal-volume check")
    additional = None if needed is None else max(0, needed - orders)
    unit_gap = divide(gap, orders * 10000)
    cutoff = None if continuous is None else divide(continuous, book.nights)
    return {
        "refund_treatment": interpretation, "observed_orders": orders, "store_nights": book.nights,
        "observed_orders_per_store_night": divide(orders, book.nights),
        "observed_variable_inr_per_order": unit, "required_orders_total": needed,
        "required_orders_per_store_night": cutoff,
        "integer_target_orders_per_store_night": None if needed is None else divide(needed, book.nights),
        "additional_orders": additional,
        "volume_growth_pct": None if additional is None else divide(100 * additional, orders),
        "required_variable_inr_per_order": divide(fixed_q4, orders * 10000),
        "required_aov_increase_inr": None if unit_gap is None or not margin_rate else unit_gap / margin_rate,
        "required_aov_increase_pct": None if not orders or not book.gross or not margin_rate else D(gap) / (book.gross * margin_rate),
        "required_fee_increase_inr": unit_gap,
        "required_fixed_cost_reduction_inr": D(gap).scaleb(-4),
        "required_fixed_cost_reduction_pct": divide(gap, book.fixed),
        "fixed_reduction_feasible_alone": gap <= fixed_q4,
        "required_rider_inr_reduction_per_order": unit_gap,
        "required_rider_total_reduction_inr": D(gap).scaleb(-4),
        "required_rider_reduction_pct": divide(gap, book.rider),
        "rider_reduction_feasible_alone": gap <= book.rider * 100,
        "volume_break_even_status": (
            "reachable_at_observed_unit_economics" if needed is not None else
            "unidentified_without_orders" if not orders else "nonpositive_unit_contribution"
        ),
    }


@dataclass(frozen=True, slots=True)
class Scenario:
    """Rate fields are fractions. Fee and response use INR and fraction per INR."""

    volume_growth: Decimal = ZERO
    aov_growth: Decimal = ZERO
    fixed_reduction: Decimal = ZERO
    rider_reduction: Decimal = ZERO
    fee_inr: Decimal = ZERO
    fee_demand_response: Decimal = ZERO
    demand_shock: Decimal = ZERO
    variable_cost_shock: Decimal = ZERO


def simulate(book, interpretation, margin_rate, plan=Scenario()):
    if min(plan.aov_growth, plan.volume_growth, plan.demand_shock, plan.variable_cost_shock) < -ONE:
        raise ValueError("Scenario scale cannot be negative")
    if not ZERO <= plan.fixed_reduction <= ONE or not ZERO <= plan.rider_reduction <= ONE:
        raise ValueError("Cost reductions must be between zero and one")
    if plan.fee_inr < ZERO or plan.fee_demand_response < ZERO or (plan.fee_inr and not plan.fee_demand_response):
        raise ValueError("Positive fee scenarios require an explicit positive demand response")
    retention = max(ZERO, ONE - plan.fee_inr * plan.fee_demand_response)
    volume = (ONE + plan.volume_growth) * (ONE + plan.demand_shock) * retention
    incremental_aov_q4 = book.gross * 100 * plan.aov_growth * margin_rate
    incremental_fee_q4 = plan.fee_inr * book.orders * 10000
    rider_q4 = book.rider * 100
    changed_rider = rider_q4 * (ONE - plan.rider_reduction) * (ONE + plan.variable_cost_shock)
    changed_pack = book.packaging * 100 * (ONE + plan.variable_cost_shock)
    before = (book.before(interpretation) + incremental_aov_q4 + incremental_fee_q4
              + rider_q4 - changed_rider + book.packaging * 100 - changed_pack) * volume
    fixed = book.fixed * 100 * (ONE - plan.fixed_reduction)
    return {
        "projected_night_orders": book.orders * volume, "pricing_demand_retention": retention,
        "projected_gross_gmv_paise": book.gross * (ONE + plan.aov_growth) * volume,
        "projected_net_gmv_paise": (book.gross * (ONE + plan.aov_growth) - book.refunds) * volume,
        "projected_delivery_fee_paise": (book.fee + plan.fee_inr * book.orders * 100) * volume,
        "projected_before_fixed_q4": before, "remaining_fixed_q4": fixed,
        "projected_night_contribution_q4": before - fixed,
        "recaptured_day_contribution_q4": ZERO, "channel_contribution_q4": before - fixed,
        "delta_vs_matched_baseline_q4": before - fixed - book.after(interpretation),
    }


def stressed_before(book, interpretation, cost_shock):
    return book.before(interpretation) - 100 * (book.rider + book.packaging) * cost_shock


def selective_result(kept, removed, recapture_sources, interpretation, avoidability, night_recapture, day_recapture,
                     demand_shock=ZERO, cost_shock=ZERO):
    """Use demand pools by city and observed receiver economics. Keep fixed costs separate."""
    if not ZERO <= avoidability <= ONE or min(night_recapture, day_recapture) < ZERO or night_recapture + day_recapture > ONE:
        raise ValueError("Invalid closure sensitivity assumptions")
    if min(demand_shock, cost_shock) < -ONE:
        raise ValueError("Closure shock cannot make demand or costs negative")
    demand = ONE + demand_shock
    transferred_night = ZERO
    transferred_day = ZERO
    night_contribution = ZERO
    day_contribution = ZERO
    for eligible_night_count, removed_count, receiver_night, receiver_day in recapture_sources:
        for eligible_count, fraction, receiver, is_night in (
            (eligible_night_count, night_recapture, receiver_night, True),
            (removed_count, day_recapture, receiver_day, False),
        ):
            if receiver.orders:
                units = eligible_count * fraction * demand
                contribution = units * stressed_before(receiver, interpretation, cost_shock) / receiver.orders
                if is_night:
                    transferred_night += units
                    night_contribution += contribution
                else:
                    transferred_day += units
                    day_contribution += contribution
    remaining_fixed = (kept.fixed + removed.fixed * (ONE - avoidability)) * 100
    before = stressed_before(kept, interpretation, cost_shock) * demand + night_contribution
    channel = before - remaining_fixed + day_contribution
    baseline = stressed_before(kept + removed, interpretation, cost_shock) * demand - (kept.fixed + removed.fixed) * 100
    return {
        "projected_night_orders": kept.orders * demand + transferred_night,
        "uncaptured_orders": removed.orders * demand - transferred_night - transferred_day,
        "recaptured_night_orders": transferred_night, "recaptured_day_orders": transferred_day,
        "remaining_fixed_q4": remaining_fixed, "avoided_fixed_q4": removed.fixed * 100 * avoidability,
        "projected_before_fixed_q4": before, "projected_night_contribution_q4": before - remaining_fixed,
        "recaptured_day_contribution_q4": day_contribution, "channel_contribution_q4": channel,
        "delta_vs_matched_baseline_q4": channel - baseline,
        "avoidability_to_match_baseline_pct": divide(stressed_before(removed, interpretation, cost_shock) * demand
                                                    - night_contribution - day_contribution, removed.fixed),
    }
