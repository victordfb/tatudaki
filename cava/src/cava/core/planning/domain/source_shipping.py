from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from cava.core.planning.domain.offer import FeeCharge, ShippingBasis, ShippingRule
from cava.core.planning.domain.values import OrderGroup
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class SourceShippingRate:
    """A source's shipping rule, until real quotes replace it (#24, #25)."""

    source: str  # the display name
    fee: Money
    free_shipping_threshold: Money | None = None  # None: never free by subtotal
    charge: FeeCharge = FeeCharge.PER_ORDER

    def __post_init__(self) -> None:
        self.rule_for(OrderGroup(self.source))  # refuses a wrong rate now, not when a plan is made

    def rule_for(self, order_group: OrderGroup) -> ShippingRule:
        return ShippingRule(order_group, self.fee, self.free_shipping_threshold, self.charge)


@dataclass(frozen=True, slots=True)
class SourceShippingEstimate:
    """The hand-filled fallback for a source with no quote or rule: fee, handling days and shipping days."""

    source: str
    fee: Money
    handling_business_days: int
    shipping_business_days: int

    def __post_init__(self) -> None:
        OrderGroup(self.source)
        if self.fee.is_negative():
            raise ValueError(f"the shipping estimate of {self.source} cannot have a negative fee {self.fee}")
        _check_days(self.handling_business_days, "handling", self.source)
        _check_days(self.shipping_business_days, "shipping", self.source)


@dataclass(frozen=True, slots=True)
class QuotedShipping:
    """A source's shipping quote for an order group; planning's own type, because context domains stay independent."""

    fee: Money
    shipping_business_days: int | None = None  # None: the quote states no delivery time

    def __post_init__(self) -> None:
        if self.fee.is_negative():
            raise ValueError(f"a shipping quote cannot have a negative fee {self.fee}")
        if self.shipping_business_days is not None:
            _check_days(self.shipping_business_days, "shipping", "a quote")


@dataclass(frozen=True, slots=True)
class ExpectedArrival:
    """The calendar date a collected offer is expected to reach the workshop and whether it comes from the estimate
    table."""

    day: date
    is_estimated: bool


def shipping_rule_of(
    order_group: OrderGroup,
    quote: QuotedShipping | None,
    rate: SourceShippingRate | None,
    estimate: SourceShippingEstimate | None,
) -> ShippingRule | None:
    """The order group's terms by basis order: quote, else its source's rule, else its source's estimate (BR-COL-14)."""
    if quote is not None:
        return quote_rule_of(order_group, quote)
    if rate is not None:
        return rate.rule_for(order_group)
    if estimate is not None:
        return ShippingRule(order_group, estimate.fee, None, FeeCharge.PER_ORDER, ShippingBasis.ESTIMATE)
    return None


def quote_rule_of(order_group: OrderGroup, quote: QuotedShipping) -> ShippingRule:
    """A quote overrides the rule completely: it is for exactly this basket, so no threshold applies (Q48 D10)."""
    return ShippingRule(order_group, quote.fee, None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE)


def apply_quotes(
    rules: Iterable[ShippingRule], order_groups: Iterable[OrderGroup], quotes: Mapping[OrderGroup, QuotedShipping]
) -> tuple[ShippingRule, ...]:
    """One rule per given group that has a quote or a rule, the quote winning; none for a group with neither."""
    rule_by_group = {rule.order_group: rule for rule in rules}
    applied = []
    for group in order_groups:
        quote = quotes.get(group)
        rule = rule_by_group.get(group) if quote is None else quote_rule_of(group, quote)
        if rule is not None:
            applied.append(rule)
    return tuple(applied)


def expected_arrival_of(
    collected_at: datetime,
    quote: QuotedShipping | None,
    estimate: SourceShippingEstimate | None,
    calendar: BusinessCalendar,
) -> ExpectedArrival | None:
    """Arrival from the snapshot's collection date, handling plus shipping days counted from the next business day;
    None when handling or shipping days are unknown."""
    if estimate is None:
        return None
    shipping_days = estimate.shipping_business_days
    is_estimated = True
    if quote is not None and quote.shipping_business_days is not None:
        shipping_days = quote.shipping_business_days
        is_estimated = False
    total_business_days = estimate.handling_business_days + shipping_days
    return ExpectedArrival(calendar.to_calendar_date(collected_at, total_business_days), is_estimated)


ACTUALS_WINDOW = 5  # the newest recorded purchases of a source that correct its estimate (Q51 D13)
MINIMUM_ACTUALS = 3  # recorded fees, or arrivals, needed before they replace the file's value


@dataclass(frozen=True, slots=True)
class ShippingActual:
    """What one recorded purchase really paid for shipping and waited, when the person said so."""

    fee: Money | None = None
    business_days: int | None = None  # from the day it was placed to the day it arrived


def adjusted_estimate(base: SourceShippingEstimate, actuals: Sequence[ShippingActual]) -> SourceShippingEstimate:
    """The hand-filled estimate corrected by what recorded purchases really paid and waited, newest first.

    Of the newest `ACTUALS_WINDOW` actuals, the fee becomes the median of the fees when at least `MINIMUM_ACTUALS` are
    known; the shipping days become the median of the business days from order to arrival minus the handling days,
    never below zero, on the same condition. Anything else keeps the file's value (Q51 D13).
    """
    recent = actuals[:ACTUALS_WINDOW]
    recent_fees = [actual.fee for actual in recent if actual.fee is not None]
    recent_days = [actual.business_days for actual in recent if actual.business_days is not None]
    fee = base.fee
    if len(recent_fees) >= MINIMUM_ACTUALS:
        sorted_fees = sorted(recent_fees)
        middle = len(sorted_fees) // 2
        if len(sorted_fees) % 2:
            fee = sorted_fees[middle]
        else:
            fee = Money.rounded_half_up((sorted_fees[middle - 1].amount + sorted_fees[middle].amount) / 2)
    shipping_days = base.shipping_business_days
    if len(recent_days) >= MINIMUM_ACTUALS:
        sorted_days = sorted(recent_days)
        middle = len(sorted_days) // 2
        median_days = (
            sorted_days[middle] if len(sorted_days) % 2 else (sorted_days[middle - 1] + sorted_days[middle] + 1) // 2
        )
        shipping_days = max(0, median_days - base.handling_business_days)
    return SourceShippingEstimate(base.source, fee, base.handling_business_days, shipping_days)


def _check_days(days: int, kind: str, owner: str) -> None:
    if isinstance(days, bool) or not isinstance(days, int):
        raise TypeError(f"the {kind} days of {owner} must be an integer, got {type(days).__name__}")
    if days < 0:
        raise ValueError(f"the {kind} days of {owner} cannot be negative, got {days}")
