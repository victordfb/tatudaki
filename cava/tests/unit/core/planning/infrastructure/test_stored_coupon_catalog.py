from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    CouponCode,
    CouponDiscount,
    CouponMinimum,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon import Coupon as StoredCoupon
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponMinimumBase,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.coupon import CouponCode as PlanningCode
from cava.core.planning.domain.coupon import CouponMinimum as PlanningMinimum
from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.planning.infrastructure.stored_coupon_catalog import StoredCouponCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")


def stored(
    repository: InMemoryCouponRepository,
    code: str = "TATU10",
    source: str = "Kabum",
    discount: CouponDiscount | None = None,
    **terms: object,
) -> StoredCoupon:
    coupon, event = StoredCoupon.add(
        **{
            "source": source,
            "code": CouponCode(code),
            "discount": discount or PercentDiscount(Decimal("10")),
            "now": NOW - timedelta(days=10),
            "by": "victor",
            **terms,
        }  # type: ignore[arg-type]
    )
    repository.add(coupon, event)
    return coupon


def verify(repository: InMemoryCouponRepository, coupon: StoredCoupon, at: datetime) -> StoredCoupon:
    result = coupon.verify("victor", at)
    assert isinstance(result, Ok)
    verified, event = result.value
    repository.save(verified, event)
    return verified


def planning_coupons(
    repository: InMemoryCouponRepository, groups: frozenset[OrderGroup], at: datetime = NOW
) -> tuple[Coupon, ...]:
    return StoredCouponCatalog(repository).coupons_for(groups, at)


def test_every_field_of_a_stored_coupon_is_copied_to_the_planning_coupon() -> None:
    repository = InMemoryCouponRepository()
    expiry = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    coupon = stored(
        repository,
        discount=PercentDiscount(Decimal("12.5"), Money.of("200.00")),
        seller="Loja A",
        minimum=CouponMinimum(Money.of("1000.00"), MinimumBase.ELIGIBLE_ITEMS),
        eligible_product_ids=frozenset({"ryzen", "fan"}),
        eligibility_known=False,
        stackable=False,
        multi_use=True,
        expires_at=expiry,
        cashback_provider="Méliuz",
    )
    verify(repository, coupon, NOW)

    [planned] = planning_coupons(repository, frozenset({OrderGroup("Kabum", "Loja A")}))

    assert planned == Coupon(
        code=PlanningCode("TATU10"),
        order_group=OrderGroup("Kabum", "Loja A"),
        discount=PercentOff(Decimal("12.5"), Money.of("200.00")),
        minimum=PlanningMinimum(Money.of("1000.00"), CouponMinimumBase.ELIGIBLE_ITEMS),
        eligible_products=frozenset({ProductId("ryzen"), ProductId("fan")}),
        stackable=False,
        multi_use=True,
        expires_at=expiry,
        verification=CouponVerification.VERIFIED,
        eligibility_known=False,
        cashback_provider="Méliuz",
    )


def test_defaults_are_copied_too() -> None:
    repository = InMemoryCouponRepository()
    stored(repository)

    [planned] = planning_coupons(repository, frozenset({KABUM}))

    assert planned.minimum is None
    assert planned.eligible_products is None
    assert planned.stackable is None
    assert planned.multi_use is False
    assert planned.expires_at is None
    assert planned.eligibility_known is True
    assert planned.cashback_provider is None
    assert planned.order_group == KABUM


@pytest.mark.parametrize("base", list(MinimumBase))
def test_each_minimum_base_maps_to_the_planning_base(base: MinimumBase) -> None:
    repository = InMemoryCouponRepository()
    stored(repository, minimum=CouponMinimum(Money.of("10.00"), base))

    [planned] = planning_coupons(repository, frozenset({KABUM}))

    assert planned.minimum is not None
    assert planned.minimum.base.value == base.value


@pytest.mark.parametrize(
    ("discount", "expected"),
    [
        (PercentDiscount(Decimal("10")), PercentOff(Decimal("10"))),
        (PercentDiscount(Decimal("10"), Money.of("5.00")), PercentOff(Decimal("10"), Money.of("5.00"))),
        (AmountDiscount(Money.of("50.00")), AmountOff(Money.of("50.00"))),
        (FreeShippingDiscount(), FreeShipping()),
    ],
)
def test_every_discount_kind_maps_and_builds_a_valid_planning_coupon(
    discount: CouponDiscount, expected: object
) -> None:
    repository = InMemoryCouponRepository()
    stored(repository, discount=discount)

    [planned] = planning_coupons(repository, frozenset({KABUM}))

    assert planned.discount == expected


def test_both_contexts_agree_on_what_an_invalid_discount_is() -> None:
    for percent in (Decimal(0), Decimal(100), Decimal(-1)):
        with pytest.raises(ValueError, match="between 0 and 100"):
            PercentDiscount(percent)
        with pytest.raises(ValueError, match="between 0 and 100"):
            PercentOff(percent)
    for code in ("", " ", "A B"):
        with pytest.raises(ValueError, match="coupon code"):
            CouponCode(code)
        with pytest.raises(ValueError, match="coupon code"):
            PlanningCode(code)


def test_verification_is_read_at_the_planning_instant() -> None:
    repository = InMemoryCouponRepository()
    verified_on_the_20th = stored(repository, "FRESH")
    verified_on_the_10th = stored(repository, "OLD")
    verify(repository, verified_on_the_20th, NOW)
    verify(repository, verified_on_the_10th, NOW - timedelta(days=10))
    stored(repository, "NEVER")
    failed = stored(repository, "BAD")
    repository.save(*failed.mark_failed("victor", NOW))

    result = {coupon.code.value: coupon.verification for coupon in planning_coupons(repository, frozenset({KABUM}))}

    assert result == {
        "FRESH": CouponVerification.VERIFIED,
        "OLD": CouponVerification.UNVERIFIED,
        "NEVER": CouponVerification.UNVERIFIED,
        "BAD": CouponVerification.FAILED,
    }


def test_the_window_end_is_inclusive_for_planning() -> None:
    repository = InMemoryCouponRepository()
    coupon = stored(repository)
    verify(repository, coupon, NOW)
    end = NOW + timedelta(days=7)

    [at_end] = planning_coupons(repository, frozenset({KABUM}), end)
    [after] = planning_coupons(repository, frozenset({KABUM}), end + timedelta(microseconds=1))

    assert at_end.verification is CouponVerification.VERIFIED
    assert after.verification is CouponVerification.UNVERIFIED


def test_a_failed_coupon_is_passed_on_so_planning_drops_it() -> None:
    repository = InMemoryCouponRepository()
    coupon = stored(repository)
    repository.save(*coupon.mark_failed("victor", NOW))

    [planned] = planning_coupons(repository, frozenset({KABUM}), NOW + timedelta(days=60))

    assert planned.verification is CouponVerification.FAILED


def test_expired_coupons_are_left_out_only_after_their_last_instant() -> None:
    repository = InMemoryCouponRepository()
    last = datetime(2026, 12, 20, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    stored(repository, expires_at=last)

    assert len(planning_coupons(repository, frozenset({KABUM}), last)) == 1
    assert planning_coupons(repository, frozenset({KABUM}), last + timedelta(microseconds=1)) == ()


def test_only_the_requested_order_groups_are_returned() -> None:
    repository = InMemoryCouponRepository()
    stored(repository, "A", "Kabum")
    stored(repository, "B", "Pichau")
    stored(repository, "C", "Kabum", seller="Loja A")

    assert [c.code.value for c in planning_coupons(repository, frozenset({KABUM}))] == ["A"]
    assert [c.code.value for c in planning_coupons(repository, frozenset({PICHAU}))] == ["B"]
    assert [c.code.value for c in planning_coupons(repository, frozenset({OrderGroup("Kabum", "Loja A")}))] == ["C"]
    assert sorted(c.code.value for c in planning_coupons(repository, frozenset({KABUM, PICHAU}))) == ["A", "B"]
    assert planning_coupons(repository, frozenset({OrderGroup("Kabum", "Loja B")})) == ()
    assert planning_coupons(repository, frozenset()) == ()


def test_price_bases_come_from_the_given_rules_for_the_requested_sources() -> None:
    kabum_rule = CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)
    pichau_rule = CouponPriceBaseRule("Pichau", CouponPriceBase.PIX_PRICE)
    catalog = StoredCouponCatalog(InMemoryCouponRepository(), [kabum_rule, pichau_rule])

    assert catalog.coupon_price_bases_for(frozenset({"Kabum"})) == (kabum_rule,)
    assert catalog.coupon_price_bases_for(frozenset({"Kabum", "Pichau"})) == (kabum_rule, pichau_rule)
    assert catalog.coupon_price_bases_for(frozenset({"Terabyte"})) == ()
    assert StoredCouponCatalog(InMemoryCouponRepository()).coupon_price_bases_for(frozenset({"Kabum"})) == ()
