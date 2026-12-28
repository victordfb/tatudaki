from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from cava.core.planning.domain.offer import (
    STALE_AFTER,
    FeeCharge,
    Offer,
    OfferId,
    PixDiscountRule,
    ShippingBasis,
    ShippingRule,
)
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

SEEN_AT = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def an_offer(
    *,
    unit_prices: frozendict[PaymentMethod, Money] | None = None,
    stock: int | None = None,
    per_customer_limit: int | None = None,
    seen_at: datetime = SEEN_AT,
    expected_arrival: date | None = date(2026, 12, 24),
    arrival_is_estimated: bool = False,
) -> Offer:
    return Offer(
        offer_id=OfferId("kabum-ryzen-5-7600"),
        product_id=ProductId("ryzen-5-7600"),
        order_group=OrderGroup("Kabum"),
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("1049.00")}) if unit_prices is None else unit_prices,
        stock=stock,
        per_customer_limit=per_customer_limit,
        seen_at=seen_at,
        expected_arrival=expected_arrival,
        arrival_is_estimated=arrival_is_estimated,
    )


@pytest.mark.parametrize("blank", ["", "  "])
def test_offer_id_cannot_be_blank(blank: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        OfferId(blank)


@pytest.mark.parametrize(
    ("stock", "per_customer_limit", "expected_units"),
    [(None, None, None), (10, None, 10), (None, 2, 2), (10, 2, 2), (1, 5, 1), (0, None, 0)],
)
def test_available_units_is_the_smallest_known_bound(
    stock: int | None, per_customer_limit: int | None, expected_units: int | None
) -> None:
    assert an_offer(stock=stock, per_customer_limit=per_customer_limit).available_units == expected_units


def test_offer_needs_at_least_one_price() -> None:
    with pytest.raises(ValueError, match="no price"):
        an_offer(unit_prices=frozendict())


@pytest.mark.parametrize("price", ["0", "-1.00"])
def test_offer_prices_must_be_positive(price: str) -> None:
    with pytest.raises(ValueError, match="non-positive"):
        an_offer(unit_prices=frozendict({PaymentMethod.PIX: Money.of(price)}))


def test_offer_rejects_negative_stock() -> None:
    with pytest.raises(ValueError, match="negative stock"):
        an_offer(stock=-1)


def test_offer_rejects_negative_per_customer_limit() -> None:
    with pytest.raises(ValueError, match="negative per-customer limit"):
        an_offer(per_customer_limit=-1)


def test_offer_rejects_a_naive_seen_at() -> None:
    with pytest.raises(ValueError, match="naive"):
        an_offer(seen_at=datetime(2026, 12, 20, 10, 0))


def test_offer_stores_its_prices_as_a_frozendict_even_from_a_plain_mapping() -> None:
    offer = an_offer(unit_prices={PaymentMethod.PIX: Money.of("999.00")})  # type: ignore[arg-type]

    assert type(offer.unit_prices) is frozendict
    assert offer.unit_price_for(PaymentMethod.PIX) == Money.of("999.00")


def test_unit_price_for_a_method_without_price_is_none() -> None:
    assert an_offer().unit_price_for(PaymentMethod.PIX) is None


def test_shipping_rule_accepts_a_free_shipping_fee() -> None:
    assert ShippingRule(OrderGroup("Kabum"), Money.zero()).fee == Money.zero()


def test_shipping_basis_and_fee_charge_values_are_stable() -> None:
    # Saved in the database and returned by GetPlan.
    assert [basis.value for basis in ShippingBasis] == ["quote", "rule", "estimate"]
    assert [charge.value for charge in FeeCharge] == ["per_order", "per_item"]


def test_a_shipping_rule_is_per_order_by_default() -> None:
    rule = ShippingRule(OrderGroup("Kabum"), Money.of("25.00"))

    assert (rule.charge, rule.basis) == (FeeCharge.PER_ORDER, ShippingBasis.RULE)


def test_a_shipping_rule_keeps_the_charge_and_basis_it_is_given() -> None:
    rule = ShippingRule(
        OrderGroup("Kabum"),
        Money.of("10.00"),
        Money.of("300.00"),
        FeeCharge.PER_ITEM,
        ShippingBasis.ESTIMATE,
    )

    assert (rule.charge, rule.basis) == (FeeCharge.PER_ITEM, ShippingBasis.ESTIMATE)


@pytest.mark.parametrize("charge", list(FeeCharge))
def test_shipping_rule_rejects_a_negative_fee(charge: FeeCharge) -> None:
    with pytest.raises(ValueError, match="negative"):
        ShippingRule(OrderGroup("Kabum"), Money.of("-0.01"), charge=charge)


def test_shipping_rule_has_no_free_shipping_threshold_by_default() -> None:
    assert ShippingRule(OrderGroup("Kabum"), Money.of("25.00")).free_shipping_threshold is None


@pytest.mark.parametrize("charge", list(FeeCharge))
@pytest.mark.parametrize("threshold", ["0.00", "-1.00"])
def test_shipping_rule_rejects_a_non_positive_free_shipping_threshold(threshold: str, charge: FeeCharge) -> None:
    with pytest.raises(ValueError, match="the free-shipping threshold of Kabum must be positive"):
        ShippingRule(OrderGroup("Kabum"), Money.of("25.00"), Money.of(threshold), charge)


@pytest.mark.parametrize(
    ("items_subtotal", "expected_shipping"),
    [("299.99", "25.00"), ("300.00", "0.00"), ("310.00", "0.00")],
)
def test_shipping_is_waived_at_or_above_the_free_shipping_threshold(
    items_subtotal: str, expected_shipping: str
) -> None:
    rule = ShippingRule(OrderGroup("Kabum"), Money.of("25.00"), Money.of("300.00"))

    assert rule.shipping_for(Money.of(items_subtotal), 3) == Money.of(expected_shipping)


@pytest.mark.parametrize(
    ("items_subtotal", "expected_shipping"),
    [("299.99", "30.00"), ("300.00", "0.00"), ("310.00", "0.00")],
)
def test_a_per_item_fee_is_also_waived_at_or_above_the_free_shipping_threshold(
    items_subtotal: str, expected_shipping: str
) -> None:
    rule = ShippingRule(OrderGroup("Kabum"), Money.of("10.00"), Money.of("300.00"), FeeCharge.PER_ITEM)

    assert rule.shipping_for(Money.of(items_subtotal), 3) == Money.of(expected_shipping)


def test_a_fixed_fee_is_paid_once_however_many_units_the_order_has() -> None:
    # AC1.1: R$ 29.90 fixed, an order of 3 units pays 29.90.
    rule = ShippingRule(OrderGroup("Pichau"), Money.of("29.90"))

    assert rule.shipping_for(Money.of("300.00"), 3) == Money.of("29.90")
    assert rule.shipping_for(Money.of("300.00"), 1) == Money.of("29.90")


@pytest.mark.parametrize(("units", "expected_shipping"), [(3, "30.00"), (1, "10.00")])
def test_a_per_item_fee_is_multiplied_by_every_unit_of_the_order(units: int, expected_shipping: str) -> None:
    # AC1.2: R$ 10.00 per item; 3 units pay 30.00, whether needed or extras.
    rule = ShippingRule(OrderGroup("Kabum"), Money.of("10.00"), charge=FeeCharge.PER_ITEM)

    assert rule.shipping_for(Money.of("100.00"), units) == Money.of(expected_shipping)


def test_without_a_threshold_the_fee_is_always_charged() -> None:
    rule = ShippingRule(OrderGroup("Kabum"), Money.of("25.00"))

    assert rule.shipping_for(Money.of("10000.00"), 1) == Money.of("25.00")


def test_a_threshold_on_a_zero_fee_changes_nothing() -> None:
    rule = ShippingRule(OrderGroup("Kabum"), Money.zero(), Money.of("300.00"))

    assert rule.shipping_for(Money.of("100.00"), 1) == Money.zero()


KABUM_PIX_10 = PixDiscountRule("Kabum", Decimal("10"))


@pytest.mark.parametrize("blank", ["", "  "])
def test_pix_rule_needs_a_source(blank: str) -> None:
    with pytest.raises(ValueError, match="source"):
        PixDiscountRule(blank, Decimal("10"))


@pytest.mark.parametrize("percent", [10, 10.0, "10"])
def test_pix_rule_percent_must_be_a_decimal(percent: object) -> None:
    with pytest.raises(TypeError, match="Decimal"):
        PixDiscountRule("Kabum", percent)  # type: ignore[arg-type]


@pytest.mark.parametrize("percent", ["0", "100", "-5", "100.01"])
def test_pix_rule_percent_must_be_between_0_and_100(percent: str) -> None:
    with pytest.raises(ValueError, match="Kabum"):
        PixDiscountRule("Kabum", Decimal(percent))


@pytest.mark.parametrize(
    ("card_price", "percent", "expected_pix_price"),
    [("1099.90", "10", "989.91"), ("0.05", "10", "0.05"), ("100.00", "12.5", "87.50")],
)
def test_pix_rule_prices_per_unit_rounding_half_up(card_price: str, percent: str, expected_pix_price: str) -> None:
    rule = PixDiscountRule("Kabum", Decimal(percent))

    assert rule.pix_price_for(Money.of(card_price)) == Money.of(expected_pix_price)


def test_pix_rule_leaves_no_price_when_it_rounds_to_zero() -> None:
    assert PixDiscountRule("Kabum", Decimal("99.5")).pix_price_for(Money.of("0.01")) is None


def test_listing_pix_price_beats_the_source_rule() -> None:
    offer = an_offer(
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("1099.90"), PaymentMethod.PIX: Money.of("956.91")})
    )

    assert offer.with_pix_rule(KABUM_PIX_10) is offer


def test_source_rule_derives_pix_for_a_card_only_listing_and_keeps_the_card_price() -> None:
    offer = an_offer(unit_prices=frozendict({PaymentMethod.CARD: Money.of("1099.90")}))

    priced = offer.with_pix_rule(KABUM_PIX_10)

    assert priced.unit_prices == frozendict(
        {PaymentMethod.CARD: Money.of("1099.90"), PaymentMethod.PIX: Money.of("989.91")}
    )
    assert type(priced.unit_prices) is frozendict
    assert priced.offer_id == offer.offer_id


def test_source_rule_leaves_a_pix_only_listing_unchanged() -> None:
    offer = an_offer(unit_prices=frozendict({PaymentMethod.PIX: Money.of("55.00")}))

    assert offer.with_pix_rule(KABUM_PIX_10) is offer


def test_source_rule_leaves_a_listing_card_only_when_the_derived_price_rounds_to_zero() -> None:
    offer = an_offer(unit_prices=frozendict({PaymentMethod.CARD: Money.of("0.01")}))

    assert offer.with_pix_rule(PixDiscountRule("Kabum", Decimal("99.5"))) is offer


def test_a_rule_of_another_source_cannot_price_the_offer() -> None:
    with pytest.raises(ValueError, match="Terabyte"):
        an_offer().with_pix_rule(PixDiscountRule("Terabyte", Decimal("10")))


@pytest.mark.parametrize(
    ("elapsed", "is_older"),
    [
        (timedelta(hours=24), False),
        (timedelta(hours=24, seconds=1), True),
        (timedelta(hours=1), False),
        (timedelta(hours=-1), False),
    ],
    ids=["exactly 24 h", "one second more", "recent", "seen in the future"],
)
def test_an_offer_is_older_than_an_age_only_when_strictly_past_it(elapsed: timedelta, is_older: bool) -> None:
    assert timedelta(hours=24) == STALE_AFTER
    assert an_offer().is_older_than(STALE_AFTER, SEEN_AT + elapsed) is is_older


@pytest.mark.parametrize("now_zone", [UTC, timezone(timedelta(hours=9))])
def test_the_age_compares_instants_across_utc_offsets(now_zone: timezone) -> None:
    exactly_24_hours_later = (SEEN_AT + timedelta(hours=24)).astimezone(now_zone)

    assert not an_offer().is_older_than(STALE_AFTER, exactly_24_hours_later)
    assert an_offer().is_older_than(STALE_AFTER, exactly_24_hours_later + timedelta(seconds=1))


def test_the_age_counts_elapsed_time_across_a_clock_change() -> None:
    # New York skipped an hour on 8 March 2026, so these wall clocks 24 h apart are 23 h apart.
    new_york = ZoneInfo("America/New_York")
    offer = an_offer(seen_at=datetime(2026, 3, 7, 12, 0, tzinfo=new_york))

    assert not offer.is_older_than(timedelta(hours=23), datetime(2026, 3, 8, 12, 0, tzinfo=new_york))
    assert offer.is_older_than(timedelta(hours=23), datetime(2026, 3, 8, 12, 0, 1, tzinfo=new_york))


@pytest.mark.parametrize(
    ("deadline", "expected_arrival", "expected_days"),
    [
        (date(2027, 1, 15), date(2027, 1, 13), 0),
        (date(2027, 1, 15), date(2027, 1, 15), 0),
        (date(2027, 1, 15), date(2027, 1, 16), 1),
        (date(2027, 1, 15), date(2027, 1, 18), 3),
        (date(2026, 12, 30), date(2027, 1, 2), 3),
        (date(2027, 1, 30), date(2027, 2, 2), 3),
        (date(2028, 2, 28), date(2028, 3, 1), 2),
    ],
    ids=["before", "on the day", "one day after", "over a weekend", "over a year end", "over a month end", "leap day"],
)
def test_days_late_counts_calendar_days_after_the_deadline(
    deadline: date, expected_arrival: date, expected_days: int
) -> None:
    assert an_offer(expected_arrival=expected_arrival).days_late(deadline) == expected_days


def test_an_offer_without_an_expected_arrival_has_no_lateness() -> None:
    with pytest.raises(ValueError, match="kabum-ryzen-5-7600 has no expected arrival"):
        an_offer(expected_arrival=None).days_late(date(2027, 1, 15))


def test_an_offer_is_not_an_estimated_arrival_by_default() -> None:
    assert an_offer().arrival_is_estimated is False


def test_an_offer_keeps_its_estimated_arrival_mark() -> None:
    offer = an_offer(expected_arrival=date(2026, 12, 30), arrival_is_estimated=True)

    assert (offer.expected_arrival, offer.arrival_is_estimated) == (date(2026, 12, 30), True)


def test_an_offer_cannot_be_marked_as_estimated_without_an_arrival_date() -> None:
    with pytest.raises(
        ValueError, match="offer kabum-ryzen-5-7600 cannot be marked as an estimated arrival without a date"
    ):
        an_offer(expected_arrival=None, arrival_is_estimated=True)
