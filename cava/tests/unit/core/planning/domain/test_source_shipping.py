from datetime import UTC, date, datetime

import pytest

from cava.core.planning.domain.offer import FeeCharge, ShippingBasis, ShippingRule
from cava.core.planning.domain.source_shipping import (
    ExpectedArrival,
    QuotedShipping,
    SourceShippingEstimate,
    SourceShippingRate,
    expected_arrival_of,
    shipping_rule_of,
)
from cava.core.planning.domain.values import OrderGroup
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM = OrderGroup("Kabum")
CALENDAR = BusinessCalendar()
FRIDAY = datetime(2026, 12, 18, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM_ESTIMATE = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)
KABUM_RATE = SourceShippingRate("Kabum", Money.of("29.90"))


def test_a_rate_builds_the_rule_of_the_order_group() -> None:
    rule = SourceShippingRate("Kabum", Money.of("10.00"), Money.of("300.00"), FeeCharge.PER_ITEM).rule_for(KABUM)

    assert rule == ShippingRule(KABUM, Money.of("10.00"), Money.of("300.00"), FeeCharge.PER_ITEM)
    assert rule.basis is ShippingBasis.RULE


def test_a_rate_defaults_to_a_per_order_fee_without_a_threshold() -> None:
    rule = KABUM_RATE.rule_for(KABUM)

    assert (rule.fee, rule.free_shipping_threshold, rule.charge, rule.basis) == (
        Money.of("29.90"),
        None,
        FeeCharge.PER_ORDER,
        ShippingBasis.RULE,
    )


@pytest.mark.parametrize("charge", list(FeeCharge))
def test_a_rate_refuses_a_negative_fee_when_created(charge: FeeCharge) -> None:
    with pytest.raises(ValueError, match=r"the shipping fee of Kabum cannot be negative, got -0.01 BRL"):
        SourceShippingRate("Kabum", Money.of("-0.01"), charge=charge)


@pytest.mark.parametrize("threshold", ["0.00", "-1.00"])
def test_a_rate_refuses_a_non_positive_threshold_when_created(threshold: str) -> None:
    with pytest.raises(ValueError, match="the free-shipping threshold of Kabum must be positive"):
        SourceShippingRate("Kabum", Money.of("25.00"), Money.of(threshold))


def test_a_rate_refuses_a_blank_source() -> None:
    with pytest.raises(ValueError, match="an order group source cannot be blank"):
        SourceShippingRate(" ", Money.of("25.00"))


@pytest.mark.parametrize(("handling", "shipping"), [(0, 0), (2, 5), (0, 3)])
def test_an_estimate_accepts_zero_or_positive_days(handling: int, shipping: int) -> None:
    estimate = SourceShippingEstimate("Kabum", Money.of("45.00"), handling, shipping)

    assert (estimate.handling_business_days, estimate.shipping_business_days) == (handling, shipping)


def test_an_estimate_accepts_a_zero_fee() -> None:
    assert SourceShippingEstimate("Kabum", Money.zero(), 1, 1).fee == Money.zero()


def test_an_estimate_refuses_a_negative_fee() -> None:
    with pytest.raises(ValueError, match=r"the shipping estimate of Kabum cannot have a negative fee -0.01 BRL"):
        SourceShippingEstimate("Kabum", Money.of("-0.01"), 2, 5)


@pytest.mark.parametrize(("handling", "shipping"), [(-1, 5), (2, -1), (-2, -3)])
def test_an_estimate_refuses_negative_days(handling: int, shipping: int) -> None:
    kind, days = ("handling", handling) if handling < 0 else ("shipping", shipping)
    with pytest.raises(ValueError, match=f"the {kind} days of Kabum cannot be negative, got {days}"):
        SourceShippingEstimate("Kabum", Money.of("45.00"), handling, shipping)


@pytest.mark.parametrize(
    ("handling", "shipping", "kind", "type_name"),
    [
        (True, 5, "handling", "bool"),
        (2, False, "shipping", "bool"),
        (2.0, 5, "handling", "float"),
        (2, "5", "shipping", "str"),
    ],
)
def test_an_estimate_refuses_days_that_are_not_integers(
    handling: object, shipping: object, kind: str, type_name: str
) -> None:
    with pytest.raises(TypeError, match=f"the {kind} days of Kabum must be an integer, got {type_name}"):
        SourceShippingEstimate("Kabum", Money.of("45.00"), handling, shipping)  # type: ignore[arg-type]


def test_an_estimate_refuses_a_blank_source() -> None:
    with pytest.raises(ValueError, match="an order group source cannot be blank"):
        SourceShippingEstimate("", Money.of("45.00"), 2, 5)


def test_a_quote_has_no_delivery_time_by_default() -> None:
    assert QuotedShipping(Money.of("15.00")).shipping_business_days is None


def test_a_quote_accepts_zero_business_days() -> None:
    assert QuotedShipping(Money.of("15.00"), 0).shipping_business_days == 0


def test_an_empty_quote_is_a_free_quote() -> None:
    assert QuotedShipping(Money.zero()).fee == Money.zero()


def test_a_quote_refuses_a_negative_fee() -> None:
    with pytest.raises(ValueError, match=r"a shipping quote cannot have a negative fee -0.01 BRL"):
        QuotedShipping(Money.of("-0.01"))


@pytest.mark.parametrize(("days", "type_name"), [(True, "bool"), (False, "bool"), (2.0, "float"), ("3", "str")])
def test_a_quote_refuses_shipping_days_that_are_not_integers(days: object, type_name: str) -> None:
    with pytest.raises(TypeError, match=f"the shipping days of a quote must be an integer, got {type_name}"):
        QuotedShipping(Money.of("15.00"), days)  # type: ignore[arg-type]


def test_a_quote_refuses_negative_shipping_days() -> None:
    with pytest.raises(ValueError, match="the shipping days of a quote cannot be negative, got -1"):
        QuotedShipping(Money.of("15.00"), -1)


@pytest.mark.parametrize(
    ("quote", "rate", "estimate", "expected"),
    [
        (
            QuotedShipping(Money.of("12.00")),
            KABUM_RATE,
            KABUM_ESTIMATE,
            ShippingRule(KABUM, Money.of("12.00"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE),
        ),
        (
            QuotedShipping(Money.of("12.00")),
            KABUM_RATE,
            None,
            ShippingRule(KABUM, Money.of("12.00"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE),
        ),
        (
            QuotedShipping(Money.of("12.00")),
            None,
            None,
            ShippingRule(KABUM, Money.of("12.00"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE),
        ),
        (
            None,
            SourceShippingRate("Kabum", Money.of("29.90"), Money.of("300.00"), FeeCharge.PER_ITEM),
            KABUM_ESTIMATE,
            ShippingRule(KABUM, Money.of("29.90"), Money.of("300.00"), FeeCharge.PER_ITEM, ShippingBasis.RULE),
        ),
        (
            None,
            KABUM_RATE,
            None,
            ShippingRule(KABUM, Money.of("29.90"), None, FeeCharge.PER_ORDER, ShippingBasis.RULE),
        ),
        (
            None,
            None,
            KABUM_ESTIMATE,
            ShippingRule(KABUM, Money.of("45.00"), None, FeeCharge.PER_ORDER, ShippingBasis.ESTIMATE),
        ),
        (None, None, None, None),
    ],
    ids=[
        "quote over rule and estimate",
        "quote over rule",
        "quote only",
        "rule over estimate",
        "rule only",
        "estimate only",
        "nothing",
    ],
)
def test_shipping_rule_of_follows_the_basis_order(
    quote: QuotedShipping | None,
    rate: SourceShippingRate | None,
    estimate: SourceShippingEstimate | None,
    expected: ShippingRule | None,
) -> None:
    assert shipping_rule_of(KABUM, quote, rate, estimate) == expected


def test_the_expected_arrival_counts_handling_and_shipping_business_days() -> None:
    # AC5.1: collected Fri 18 Dec 2026, handling 2 + shipping 5 -> Wed 30 Dec 2026, marked as estimated.
    arrival = expected_arrival_of(FRIDAY, None, KABUM_ESTIMATE, CALENDAR)

    assert arrival == ExpectedArrival(date(2026, 12, 30), is_estimated=True)


@pytest.mark.parametrize(
    "collected_at",
    [
        datetime(2026, 12, 19, 9, 0, tzinfo=BUSINESS_TIME_ZONE),  # Saturday
        datetime(2026, 12, 20, 9, 0, tzinfo=BUSINESS_TIME_ZONE),  # Sunday
    ],
    ids=["Saturday", "Sunday"],
)
def test_a_weekend_collection_starts_counting_on_the_next_business_day(collected_at: datetime) -> None:
    assert expected_arrival_of(collected_at, None, KABUM_ESTIMATE, CALENDAR) == ExpectedArrival(
        date(2026, 12, 30), is_estimated=True
    )


def test_eleven_business_days_from_friday_18_december_skip_christmas_and_new_year() -> None:
    # AC5.3: handling 2 + shipping 9 = 11 business days -> Wed 6 Jan 2027.
    estimate = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 9)

    assert expected_arrival_of(FRIDAY, None, estimate, CALENDAR) == ExpectedArrival(date(2027, 1, 6), is_estimated=True)


def test_a_utc_instant_on_the_next_day_counts_as_the_sao_paulo_collection_date() -> None:
    # AC5.4: 2026-12-19T01:00Z is 2026-12-18 22:00 in Sao Paulo.
    collected_at = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)

    assert expected_arrival_of(collected_at, None, KABUM_ESTIMATE, CALENDAR) == ExpectedArrival(
        date(2026, 12, 30), is_estimated=True
    )


def test_without_an_estimate_there_is_no_expected_arrival() -> None:
    # AC5.5
    assert expected_arrival_of(FRIDAY, None, None, CALENDAR) is None
    assert expected_arrival_of(FRIDAY, QuotedShipping(Money.of("12.00"), 3), None, CALENDAR) is None


def test_a_quote_with_shipping_days_gives_an_exact_arrival() -> None:
    # 2 handling + 3 shipping = 5 business days from Fri 18 Dec: 21, 22, 23, 24, 28 -> Mon 28 Dec.
    arrival = expected_arrival_of(FRIDAY, QuotedShipping(Money.of("12.00"), 3), KABUM_ESTIMATE, CALENDAR)

    assert arrival == ExpectedArrival(date(2026, 12, 28), is_estimated=False)


def test_a_quote_without_shipping_days_falls_back_to_the_estimate_days() -> None:
    arrival = expected_arrival_of(FRIDAY, QuotedShipping(Money.of("12.00")), KABUM_ESTIMATE, CALENDAR)

    assert arrival == ExpectedArrival(date(2026, 12, 30), is_estimated=True)


def test_zero_handling_and_shipping_days_arrive_on_the_collection_date() -> None:
    estimate = SourceShippingEstimate("Kabum", Money.of("45.00"), 0, 0)

    assert expected_arrival_of(FRIDAY, None, estimate, CALENDAR) == ExpectedArrival(
        date(2026, 12, 18), is_estimated=True
    )


def test_a_naive_collection_instant_is_refused() -> None:
    with pytest.raises(ValueError, match="is a naive datetime"):
        expected_arrival_of(datetime(2026, 12, 18, 10, 0), None, KABUM_ESTIMATE, CALENDAR)
