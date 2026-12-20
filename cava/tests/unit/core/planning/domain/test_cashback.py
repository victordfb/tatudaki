from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.domain.cashback import CashbackKind, CashbackRule, EarnedCashback, earned_cashback
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode
from cava.core.planning.domain.values import OrderGroup
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM = OrderGroup("Kabum")
PORTAL = CashbackKind.PORTAL
SOURCE_PROGRAM = CashbackKind.SOURCE_PROGRAM
VALID_UNTIL = datetime(2026, 12, 20, 23, 59, tzinfo=BUSINESS_TIME_ZONE)


def a_rule(
    percent: str = "3",
    *,
    provider: str = "Méliuz",
    kind: CashbackKind = PORTAL,
    cap: str | None = None,
    minimum: str | None = None,
    valid_until: datetime | None = None,
    void_with_outside_coupons: bool = False,
) -> CashbackRule:
    return CashbackRule(
        "Kabum",
        provider,
        kind,
        Decimal(percent),
        cap=None if cap is None else Money.of(cap),
        minimum=None if minimum is None else Money.of(minimum),
        valid_until=valid_until,
        void_with_outside_coupons=void_with_outside_coupons,
    )


def a_coupon(code: str = "TATU10", cashback_provider: str | None = None) -> Coupon:
    return Coupon(CouponCode(code), KABUM, AmountOff(Money.of("100.00")), cashback_provider=cashback_provider)


@pytest.mark.parametrize(
    ("source", "provider", "message"),
    [(" ", "Méliuz", "needs a source"), ("Kabum", "", "needs a provider")],
)
def test_a_rule_needs_a_source_and_a_provider(source: str, provider: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CashbackRule(source, provider, PORTAL, Decimal("3"))


def test_a_rule_needs_a_decimal_percent() -> None:
    with pytest.raises(TypeError, match="the cashback of Méliuz at Kabum needs a Decimal percent, got float"):
        CashbackRule("Kabum", "Méliuz", PORTAL, 3.0)  # type: ignore[arg-type]


@pytest.mark.parametrize("percent", ["0", "100", "-1"])
def test_a_rule_percent_is_between_0_and_100(percent: str) -> None:
    with pytest.raises(ValueError, match="must be between 0 and 100 percent"):
        a_rule(percent)


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_cap_and_minimum_must_be_positive(amount: str) -> None:
    with pytest.raises(ValueError, match="the cashback cap of Méliuz at Kabum must be positive"):
        a_rule(cap=amount)
    with pytest.raises(ValueError, match="the cashback minimum of Méliuz at Kabum must be positive"):
        a_rule(minimum=amount)


def test_a_rule_cannot_end_at_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="ends at a naive datetime"):
        a_rule(valid_until=datetime(2026, 12, 20, 23, 59))


def test_a_rule_is_keyed_by_source_and_provider_and_applies_to_every_group_of_its_source() -> None:
    rule = a_rule()

    assert rule.key == ("Kabum", "Méliuz")
    assert rule.applies_to(KABUM)
    assert rule.applies_to(OrderGroup("Kabum", "Loja parceira"))
    assert not rule.applies_to(OrderGroup("Pichau"))


@pytest.mark.parametrize(
    ("cap", "expected"),
    [("50.00", "50.00"), (None, "57.00")],
)
def test_cashback_is_the_rate_of_the_items_after_coupons_then_capped(cap: str | None, expected: str) -> None:
    assert a_rule(cap=cap).cashback_for(Money.of("2000.00"), Money.of("100.00")) == Money.of(expected)


def test_cashback_is_rounded_half_up_to_the_centavo() -> None:
    assert a_rule().cashback_for(Money.of("100.50"), Money.zero()) == Money.of("3.02")


@pytest.mark.parametrize(
    ("items_subtotal", "coupon_discount", "expected"),
    [("520.00", "30.00", "14.70"), ("500.00", "0.00", "15.00"), ("499.99", "0.00", "0.00")],
)
def test_the_minimum_is_met_by_the_items_subtotal_before_coupons(
    items_subtotal: str, coupon_discount: str, expected: str
) -> None:
    rule = a_rule(minimum="500.00")

    assert rule.cashback_for(Money.of(items_subtotal), Money.of(coupon_discount)) == Money.of(expected)


def test_validity_is_inclusive() -> None:
    rule = a_rule(valid_until=VALID_UNTIL)

    assert not rule.is_expired_at(VALID_UNTIL)
    assert rule.is_expired_at(VALID_UNTIL + timedelta(seconds=1))
    assert not a_rule().is_expired_at(VALID_UNTIL + timedelta(days=365))


def test_an_outside_coupon_voids_a_void_with_outside_coupons_rule() -> None:
    rule = a_rule(void_with_outside_coupons=True)

    assert rule.is_voided_by([a_coupon()])
    assert rule.is_voided_by([a_coupon("MELIUZ100", "Méliuz"), a_coupon("CUPONOMIA", "Cuponomia")])
    assert not rule.is_voided_by([a_coupon("MELIUZ100", "Méliuz")])
    assert not rule.is_voided_by([])


def test_without_the_flag_no_coupon_voids_the_rule() -> None:
    assert not a_rule().is_voided_by([a_coupon()])


SUBTOTAL = Money.of("2000.00")


def test_the_best_portal_is_earned() -> None:
    rules = [a_rule("3", cap="50.00"), a_rule("5", provider="Cuponomia")]

    assert earned_cashback(rules, SUBTOTAL, Money.zero(), []) == (
        EarnedCashback("Cuponomia", PORTAL, Money.of("100.00")),
    )


def test_tied_portals_earn_the_provider_name_first_in_order() -> None:
    rules = [a_rule("3", provider="Méliuz"), a_rule("3", provider="Cuponomia")]

    assert earned_cashback(rules, SUBTOTAL, Money.zero(), []) == (
        EarnedCashback("Cuponomia", PORTAL, Money.of("60.00")),
    )


def test_the_source_program_stacks_with_the_portal_sorted_by_kind() -> None:
    rules = [a_rule("1", provider="Kabum", kind=SOURCE_PROGRAM), a_rule("3", cap="50.00")]

    assert earned_cashback(rules, SUBTOTAL, Money.zero(), []) == (
        EarnedCashback("Méliuz", PORTAL, Money.of("50.00")),
        EarnedCashback("Kabum", SOURCE_PROGRAM, Money.of("20.00")),
    )


def test_a_voided_portal_gives_way_to_the_next_portal() -> None:
    rules = [a_rule("5", provider="Cuponomia", void_with_outside_coupons=True), a_rule("3")]

    assert earned_cashback(rules, SUBTOTAL, Money.of("100.00"), [a_coupon()]) == (
        EarnedCashback("Méliuz", PORTAL, Money.of("57.00")),
    )


def test_rules_that_pay_nothing_are_dropped() -> None:
    rules = [a_rule("3", minimum="5000.00"), a_rule("1", provider="Kabum", kind=SOURCE_PROGRAM, minimum="5000.00")]

    assert earned_cashback(rules, SUBTOTAL, Money.zero(), []) == ()


def test_an_earned_cashback_needs_a_positive_amount_and_a_provider() -> None:
    with pytest.raises(ValueError, match=r"the cashback of Méliuz needs a positive amount, got 0\.00"):
        EarnedCashback("Méliuz", PORTAL, Money.zero())
    with pytest.raises(ValueError, match="needs a provider"):
        EarnedCashback(" ", PORTAL, Money.of("1.00"))
