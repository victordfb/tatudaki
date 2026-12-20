from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponMinimum,
    CouponMinimumBase,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM = OrderGroup("Kabum")
NATAL_EXPIRY = datetime(2026, 12, 19, 23, 59, tzinfo=BUSINESS_TIME_ZONE)


def a_coupon(
    discount: PercentOff | AmountOff | FreeShipping,
    *,
    code: str = "TATU10",
    group: OrderGroup = KABUM,
    minimum: CouponMinimum | None = None,
    stackable: bool | None = None,
    expires_at: datetime | None = None,
    verification: CouponVerification = CouponVerification.UNVERIFIED,
    eligibility_known: bool = True,
) -> Coupon:
    return Coupon(
        CouponCode(code),
        group,
        discount,
        minimum=minimum,
        stackable=stackable,
        expires_at=expires_at,
        verification=verification,
        eligibility_known=eligibility_known,
    )


def ten_percent(cap: str | None = None) -> PercentOff:
    return PercentOff(Decimal("10"), None if cap is None else Money.of(cap))


def test_coupon_code_is_stripped_and_upper_cased() -> None:
    assert CouponCode(" tatu10 ").value == "TATU10"
    assert CouponCode("tatu10") == CouponCode("TATU10")


@pytest.mark.parametrize("blank", ["", "   "])
def test_coupon_code_cannot_be_blank(blank: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        CouponCode(blank)


def test_coupon_code_cannot_contain_whitespace() -> None:
    with pytest.raises(ValueError, match="whitespace"):
        CouponCode("TATU 10")


def test_coupon_codes_are_ordered_by_value() -> None:
    assert sorted([CouponCode("TATU10"), CouponCode("BLACK100")]) == [CouponCode("BLACK100"), CouponCode("TATU10")]


@pytest.mark.parametrize("percent", [10.0, 10])
def test_percent_off_needs_a_decimal(percent: object) -> None:
    with pytest.raises(TypeError, match="Decimal"):
        PercentOff(percent)  # type: ignore[arg-type]


@pytest.mark.parametrize("percent", ["0", "100", "-5"])
def test_percent_off_must_be_between_0_and_100(percent: str) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        PercentOff(Decimal(percent))


@pytest.mark.parametrize("cap", ["0.00", "-1.00"])
def test_percent_off_cap_must_be_positive(cap: str) -> None:
    with pytest.raises(ValueError, match="cap must be positive"):
        PercentOff(Decimal("10"), Money.of(cap))


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_amount_off_must_be_positive(amount: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        AmountOff(Money.of(amount))


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_coupon_minimum_must_be_positive(amount: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        CouponMinimum(Money.of(amount), CouponMinimumBase.ELIGIBLE_ITEMS)


def test_coupon_price_base_rule_needs_a_source() -> None:
    with pytest.raises(ValueError, match="needs a source"):
        CouponPriceBaseRule(" ", CouponPriceBase.CARD_PRICE)


def test_coupon_cannot_have_an_empty_set_of_eligible_products() -> None:
    with pytest.raises(ValueError, match="TATU10 has an empty set of eligible products"):
        Coupon(CouponCode("TATU10"), KABUM, ten_percent(), eligible_products=frozenset())


def test_coupon_stores_eligible_products_as_a_frozenset() -> None:
    coupon = Coupon(CouponCode("FIXO200"), KABUM, AmountOff(Money.of("200.00")), eligible_products={ProductId("cabo")})  # type: ignore[arg-type]

    assert coupon.eligible_products == frozenset({ProductId("cabo")})
    assert isinstance(coupon.eligible_products, frozenset)


def test_coupon_cannot_expire_at_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="TATU10 expires at a naive datetime"):
        a_coupon(ten_percent(), expires_at=datetime(2026, 12, 19, 23, 59))


def test_a_coupon_without_a_cashback_provider_comes_from_outside_any_portal() -> None:
    assert a_coupon(ten_percent()).cashback_provider is None
    assert Coupon(CouponCode("MELIUZ100"), KABUM, ten_percent(), cashback_provider="Méliuz").cashback_provider == (
        "Méliuz"
    )


@pytest.mark.parametrize("blank", ["", "  "])
def test_a_coupon_cashback_provider_cannot_be_blank(blank: str) -> None:
    with pytest.raises(ValueError, match="coupon TATU10 has a blank cashback provider"):
        Coupon(CouponCode("TATU10"), KABUM, ten_percent(), cashback_provider=blank)


@pytest.mark.parametrize(("cap", "expected_discount"), [("100.00", "100.00"), ("150.00", "150.00"), (None, "200.00")])
def test_percent_discount_is_limited_by_its_cap(cap: str | None, expected_discount: str) -> None:
    assert a_coupon(ten_percent(cap)).discount_on(Money.of("2000.00")) == Money.of(expected_discount)


def test_percent_discount_is_rounded_half_up_to_the_centavo() -> None:
    coupon = a_coupon(PercentOff(Decimal("7.5")))

    assert coupon.discount_on(Money.of("33.33")) == Money.of("2.50")


@pytest.mark.parametrize(
    ("face_value", "eligible_subtotal", "expected_discount"),
    [("200.00", "150.00", "150.00"), ("100.00", "2000.00", "100.00")],
)
def test_fixed_discount_is_at_most_the_eligible_subtotal(
    face_value: str, eligible_subtotal: str, expected_discount: str
) -> None:
    coupon = a_coupon(AmountOff(Money.of(face_value)))

    assert coupon.discount_on(Money.of(eligible_subtotal)) == Money.of(expected_discount)


@pytest.mark.parametrize(
    ("base", "expected"), [(CouponMinimumBase.ELIGIBLE_ITEMS, False), (CouponMinimumBase.WHOLE_ORDER, True)]
)
def test_minimum_is_checked_on_the_base_it_names(base: CouponMinimumBase, expected: bool) -> None:
    coupon = a_coupon(ten_percent(), minimum=CouponMinimum(Money.of("500.00"), base))

    assert coupon.minimum_met_by(Money.of("150.00"), Money.of("650.00")) is expected


def test_without_a_minimum_any_subtotal_meets_it() -> None:
    assert a_coupon(ten_percent()).minimum_met_by(Money.of("0.01"), Money.of("0.01"))


def test_a_subtotal_equal_to_the_minimum_meets_it() -> None:
    coupon = a_coupon(ten_percent(), minimum=CouponMinimum(Money.of("1500.00"), CouponMinimumBase.ELIGIBLE_ITEMS))

    assert coupon.minimum_met_by(Money.of("1500.00"), Money.of("1500.00"))


def test_expiry_is_inclusive() -> None:
    coupon = a_coupon(AmountOff(Money.of("50.00")), code="NATAL50", expires_at=NATAL_EXPIRY)

    assert not coupon.is_expired_at(NATAL_EXPIRY)
    assert coupon.is_expired_at(NATAL_EXPIRY + timedelta(seconds=1))


def test_a_coupon_without_expiry_never_expires() -> None:
    assert not a_coupon(ten_percent()).is_expired_at(datetime(2099, 1, 1, tzinfo=BUSINESS_TIME_ZONE))


@pytest.mark.parametrize(
    ("discount", "stackable", "expected"),
    [
        (ten_percent(), None, False),
        (ten_percent(), True, True),
        (ten_percent(), False, False),
        (FreeShipping(), None, True),
        (FreeShipping(), True, True),
        (FreeShipping(), False, False),
    ],
)
def test_unknown_stackability_is_non_stackable_for_a_discount_and_stackable_for_free_shipping(
    discount: PercentOff | FreeShipping, stackable: bool | None, expected: bool
) -> None:
    assert a_coupon(discount, stackable=stackable).is_stackable is expected


def test_usage_key_is_the_source_and_the_code() -> None:
    coupon = a_coupon(AmountOff(Money.of("50.00")), code="meli50", group=OrderGroup("Mercado Livre", "Loja A"))

    assert coupon.usage_key == ("Mercado Livre", CouponCode("MELI50"))


def test_eligibility_covers_the_listed_products_or_every_product() -> None:
    limited = Coupon(
        CouponCode("FIXO200"), KABUM, AmountOff(Money.of("200.00")), eligible_products=frozenset({ProductId("cabo")})
    )

    assert limited.covers(ProductId("cabo"))
    assert not limited.covers(ProductId("ssd"))
    assert a_coupon(ten_percent()).covers(ProductId("ssd"))


def test_max_discount_is_the_cap_or_the_face_value() -> None:
    assert a_coupon(ten_percent("100.00")).max_discount == Money.of("100.00")
    assert a_coupon(ten_percent()).max_discount is None
    assert a_coupon(AmountOff(Money.of("50.00"))).max_discount == Money.of("50.00")


def test_a_free_shipping_coupon_never_discounts_items() -> None:
    free_shipping = a_coupon(FreeShipping(), code="FRETEGRATIS")

    assert free_shipping.discount_on(Money.of("1600.00")) == Money.zero()
    assert free_shipping.max_discount == Money.zero()


def test_only_a_free_shipping_discount_makes_a_free_shipping_coupon() -> None:
    assert a_coupon(FreeShipping()).is_free_shipping
    assert not a_coupon(ten_percent()).is_free_shipping
    assert not a_coupon(AmountOff(Money.of("50.00"))).is_free_shipping


def test_a_coupon_is_unverified_with_known_eligibility_by_default() -> None:
    coupon = Coupon(CouponCode("TATU10"), KABUM, ten_percent())

    assert coupon.verification is CouponVerification.UNVERIFIED
    assert coupon.eligibility_known is True
    assert not coupon.is_verified


@pytest.mark.parametrize(
    ("verification", "eligibility_known", "expected"),
    [
        (CouponVerification.VERIFIED, True, True),
        (CouponVerification.VERIFIED, False, False),
        (CouponVerification.UNVERIFIED, True, False),
        (CouponVerification.FAILED, True, False),
    ],
)
def test_only_a_verified_coupon_with_known_eligibility_counts_as_verified(
    verification: CouponVerification, eligibility_known: bool, expected: bool
) -> None:
    coupon = a_coupon(ten_percent(), verification=verification, eligibility_known=eligibility_known)

    assert coupon.is_verified is expected


@pytest.mark.parametrize(
    ("verification", "expected"),
    [(CouponVerification.FAILED, True), (CouponVerification.UNVERIFIED, False), (CouponVerification.VERIFIED, False)],
)
def test_only_a_failed_coupon_is_failed(verification: CouponVerification, expected: bool) -> None:
    assert a_coupon(ten_percent(), verification=verification).is_failed is expected


@pytest.mark.parametrize(("order_subtotal", "expected"), [("999.99", False), ("1000.00", True)])
def test_a_free_shipping_coupon_waives_shipping_from_its_whole_order_minimum(
    order_subtotal: str, expected: bool
) -> None:
    fretegratis = a_coupon(
        FreeShipping(), code="FRETEGRATIS", minimum=CouponMinimum(Money.of("1000.00"), CouponMinimumBase.WHOLE_ORDER)
    )

    assert fretegratis.waives_shipping_for(Money.of(order_subtotal), Money.of(order_subtotal)) is expected


def test_a_free_shipping_coupon_without_an_eligible_item_waives_nothing() -> None:
    fretegratis = a_coupon(FreeShipping(), code="FRETEGRATIS")

    assert not fretegratis.waives_shipping_for(Money.zero(), Money.of("500.00"))


def test_a_discount_coupon_never_waives_shipping() -> None:
    assert not a_coupon(ten_percent()).waives_shipping_for(Money.of("500.00"), Money.of("500.00"))
