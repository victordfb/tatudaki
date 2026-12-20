from datetime import date, datetime

import pytest

from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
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
        expected_arrival=date(2026, 12, 24),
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


def test_shipping_rule_rejects_a_negative_fee() -> None:
    with pytest.raises(ValueError, match="negative"):
        ShippingRule(OrderGroup("Kabum"), Money.of("-0.01"))
