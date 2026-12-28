import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, ExtraItem
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponVerification
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.plan_problem import PlanProblem, UnfulfillableLine, UnfulfillableReason
from cava.core.planning.domain.plan_versions import (
    MATERIAL_AMOUNT,
    MATERIAL_PERCENT,
    PlanHistory,
    VersionReason,
    version_reasons,
)
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.money import Money
from tests.purchasing_world import NOW, a_buy_plan, a_planned_item, a_source_order, an_extra, sao_paulo

KABUM, PICHAU = OrderGroup("Kabum"), OrderGroup("Pichau")
LIST_ID = ShoppingListId.new()
DEADLINE = date(2027, 1, 20)
ON_TIME, LATE = date(2027, 1, 15), date(2027, 1, 25)


def an_offer(offer_id: str, group: OrderGroup = KABUM, *, stock: int | None = None, limit: int | None = None) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(offer_id),
        order_group=group,
        condition=Condition.NEW,
        unit_prices={PaymentMethod.CARD: Money.of("100.00")},  # type: ignore[arg-type]
        stock=stock,
        per_customer_limit=limit,
        seen_at=NOW,
        expected_arrival=None,
    )


def a_problem(*offers: Offer, coupons: tuple[Coupon, ...] = ()) -> PlanProblem:
    return PlanProblem(lines=(), offers=offers, shipping_rules=(), coupons=coupons)


def a_coupon(
    code: str, group: OrderGroup = KABUM, verification: CouponVerification = CouponVerification.VERIFIED
) -> Coupon:
    return Coupon(CouponCode(code), group, AmountOff(Money.of("10.00")), verification=verification)


def a_plan(
    price: str = "1000.00",
    *,
    offer: str = "kabum-cpu",
    quantity: int = 1,
    created_at: datetime = NOW,
    coupons: tuple[tuple[str, str], ...] = (),
    free_shipping_coupon: str | None = None,
    shipping: str = "0.00",
    extras: tuple[ExtraItem, ...] = (),
    unfulfillable: tuple[UnfulfillableLine, ...] = (),
    deadline: date | None = None,
    arrival: date | None = None,
) -> BuyPlan:
    item = a_planned_item(1, offer, "cpu", quantity, price)
    if arrival is not None:
        item = replace(item, expected_arrival=arrival)
    order = a_source_order(
        KABUM, item, shipping=shipping, coupons=coupons, free_shipping_coupon=free_shipping_coupon, extras=extras
    )
    return replace(a_buy_plan(LIST_ID, created_at, order, unfulfillable=unfulfillable), deadline=deadline)


def a_missing_line(number: int) -> UnfulfillableLine:
    return UnfulfillableLine(number, f"Line {number}", Quantity(1), UnfulfillableReason.NO_OFFERS, ())


USABLE = a_problem(an_offer("kabum-cpu"))


def test_the_thresholds_are_fifty_reais_and_one_percent() -> None:
    assert Money.of("50.00") == MATERIAL_AMOUNT
    assert Decimal(1) == MATERIAL_PERCENT


def test_the_reasons_are_the_five_codes_in_the_reported_order() -> None:
    assert [reason.value for reason in VersionReason] == [
        "total_changed",
        "offer_invalidated",
        "coupon_invalidated",
        "deadline_changed",
        "completeness_changed",
    ]


def test_an_identical_plan_with_valid_orders_has_no_reason() -> None:
    assert version_reasons(a_plan(), a_plan(), USABLE) == ()


def test_a_ten_real_fall_on_a_plan_of_nine_thousand_is_not_material() -> None:
    current, candidate = a_plan("9800.00"), a_plan("9790.00")

    assert version_reasons(current, candidate, USABLE) == ()


@pytest.mark.parametrize(
    ("current", "candidate"),
    [
        ("9800.00", "9750.00"),  # exactly R$ 50.00 down
        ("9800.00", "9850.00"),  # exactly R$ 50.00 up
        ("9800.00", "9529.99"),  # the Pichau GPU fall
        ("1000.00", "1010.00"),  # exactly 1.00% up
        ("1000.00", "990.00"),  # exactly 1.00% down
        ("100.00", "99.00"),  # 1.00% of a small total
    ],
)
def test_a_total_that_moves_by_the_amount_or_the_percent_or_more_is_material(current: str, candidate: str) -> None:
    assert version_reasons(a_plan(current), a_plan(candidate), USABLE) == (VersionReason.TOTAL_CHANGED,)


@pytest.mark.parametrize(
    ("current", "candidate"),
    [
        ("9800.00", "9750.01"),  # R$ 49.99 on a total above R$ 5,000.00 is under both limits
        ("9800.00", "9849.99"),
        ("1000.00", "1009.99"),  # 0.999% under R$ 50.00
        ("1000.00", "990.01"),
        ("100.00", "99.01"),  # 0.99%
        ("5000.00", "5049.99"),  # R$ 49.99 is 0.9998%
    ],
)
def test_a_total_that_moves_by_less_than_both_limits_is_not_material(current: str, candidate: str) -> None:
    assert version_reasons(a_plan(current), a_plan(candidate), USABLE) == ()


def test_the_percent_is_exact_decimal_arithmetic_without_rounding() -> None:
    assert version_reasons(a_plan("3333.33"), a_plan("3366.67"), USABLE) == (VersionReason.TOTAL_CHANGED,)
    assert version_reasons(a_plan("3333.33"), a_plan("3366.66"), USABLE) == ()  # 33.33 is 0.99999% of 3333.33


def test_the_total_compared_is_the_real_total_after_cashback_and_coupons() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))
    candidate = a_plan("1000.00")

    assert current.real_total == Money.of("990.00")
    assert version_reasons(current, candidate, a_problem(an_offer("kabum-cpu"), coupons=(a_coupon("CUPOM10"),))) == (
        VersionReason.TOTAL_CHANGED,
    )


def test_a_zero_current_total_only_uses_the_amount_test() -> None:
    zero = a_plan("0.00")

    assert version_reasons(zero, a_plan("0.00"), USABLE) == ()
    assert version_reasons(zero, a_plan("49.99"), USABLE) == ()
    assert version_reasons(zero, a_plan("50.00"), USABLE) == (VersionReason.TOTAL_CHANGED,)


def test_an_offer_the_current_plan_buys_that_is_no_longer_a_candidate_invalidates_it_even_when_the_total_rises() -> (
    None
):
    current, candidate = a_plan("1000.00"), a_plan("1005.00", offer="kabum-cpu-2")

    assert version_reasons(current, candidate, a_problem(an_offer("kabum-cpu-2"))) == (VersionReason.OFFER_INVALIDATED,)


def test_a_candidate_with_stock_below_the_planned_units_is_invalidated() -> None:
    current = a_plan("100.00", quantity=3)

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", stock=2))) == (
        VersionReason.OFFER_INVALIDATED,
    )


def test_a_per_customer_limit_below_the_planned_units_is_invalidated() -> None:
    current = a_plan("100.00", quantity=3)

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", limit=1))) == (
        VersionReason.OFFER_INVALIDATED,
    )


def test_stock_equal_to_the_planned_units_and_unknown_stock_are_still_valid() -> None:
    current = a_plan("100.00", quantity=3)

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", stock=3))) == ()
    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", stock=None))) == ()


def test_the_units_of_an_offer_bought_as_item_and_extra_add_up_against_its_stock() -> None:
    extra = an_extra(None, "kabum-cpu", "cpu", 2, "100.00")
    current = a_plan("100.00", quantity=2, extras=(extra,))

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", stock=3))) == (
        VersionReason.OFFER_INVALIDATED,
    )
    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu", stock=4))) == ()


def test_an_extra_that_is_no_longer_a_candidate_invalidates_the_plan() -> None:
    extra = an_extra(None, "kabum-pasta", "pasta", 1, "10.00")
    current = a_plan("100.00", extras=(extra,))

    assert version_reasons(current, current, USABLE) == (VersionReason.OFFER_INVALIDATED,)


def test_a_coupon_no_longer_among_the_verified_coupons_of_its_group_invalidates_the_plan() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu"))) == (VersionReason.COUPON_INVALIDATED,)


def test_a_coupon_that_is_only_unverified_now_is_no_longer_usable() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))
    problem = a_problem(
        an_offer("kabum-cpu"), coupons=(a_coupon("CUPOM10", verification=CouponVerification.UNVERIFIED),)
    )

    assert version_reasons(current, current, problem) == (VersionReason.COUPON_INVALIDATED,)


def test_a_coupon_of_another_group_is_not_the_one_the_plan_applied() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))
    problem = a_problem(an_offer("kabum-cpu"), coupons=(a_coupon("CUPOM10", PICHAU),))

    assert version_reasons(current, current, problem) == (VersionReason.COUPON_INVALIDATED,)


def test_a_coupon_still_verified_in_its_group_keeps_the_plan_valid() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu"), coupons=(a_coupon("CUPOM10"),))) == ()


def test_the_free_shipping_coupon_counts_as_an_applied_coupon() -> None:
    current = a_plan("1000.00", free_shipping_coupon="FRETE")

    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu"))) == (VersionReason.COUPON_INVALIDATED,)
    assert version_reasons(current, current, a_problem(an_offer("kabum-cpu"), coupons=(a_coupon("FRETE"),))) == ()


@pytest.mark.parametrize(
    ("current", "candidate"),
    [(True, False), (False, True), (True, None), (None, True), (False, None), (None, False)],
)
def test_a_change_of_the_deadline_outcome_is_material_and_none_is_a_third_value(
    current: bool | None, candidate: bool | None
) -> None:
    def plan(met: bool | None) -> BuyPlan:
        if met is None:
            return a_plan()
        return a_plan(deadline=DEADLINE, arrival=ON_TIME if met else LATE)

    assert plan(True).deadline_met is True
    assert plan(False).deadline_met is False
    assert plan(None).deadline_met is None
    assert version_reasons(plan(current), plan(candidate), USABLE) == (VersionReason.DEADLINE_CHANGED,)


def test_the_same_deadline_outcome_is_not_a_reason() -> None:
    late = a_plan(deadline=DEADLINE, arrival=LATE)

    assert version_reasons(late, a_plan(deadline=DEADLINE, arrival=LATE), USABLE) == ()


def test_gaining_or_losing_an_unfulfillable_line_is_a_completeness_change() -> None:
    complete, incomplete = a_plan(), a_plan(unfulfillable=(a_missing_line(2),))

    assert version_reasons(complete, incomplete, USABLE) == (VersionReason.COMPLETENESS_CHANGED,)
    assert version_reasons(incomplete, complete, USABLE) == (VersionReason.COMPLETENESS_CHANGED,)


def test_a_different_set_of_unfulfillable_lines_is_a_change_but_a_different_reason_text_is_not() -> None:
    two, three = a_plan(unfulfillable=(a_missing_line(2),)), a_plan(unfulfillable=(a_missing_line(3),))
    other_reason = UnfulfillableLine(2, "Line 2", Quantity(1), UnfulfillableReason.NO_OFFERS, ("ref",))

    assert version_reasons(two, three, USABLE) == (VersionReason.COMPLETENESS_CHANGED,)
    assert version_reasons(two, a_plan(unfulfillable=(other_reason,)), USABLE) == ()


def test_every_reason_that_applies_is_given_in_the_reported_order() -> None:
    current = a_plan("1000.00", coupons=(("CUPOM10", "10.00"),))
    candidate = replace(
        a_plan("2000.00", offer="kabum-cpu-2", unfulfillable=(a_missing_line(2),), deadline=DEADLINE, arrival=LATE),
    )

    assert version_reasons(current, candidate, a_problem(an_offer("kabum-cpu-2"))) == (
        VersionReason.TOTAL_CHANGED,
        VersionReason.OFFER_INVALIDATED,
        VersionReason.COUPON_INVALIDATED,
        VersionReason.DEADLINE_CHANGED,
        VersionReason.COMPLETENESS_CHANGED,
    )


def test_a_different_proof_of_optimality_alone_is_never_a_reason() -> None:
    current = replace(a_plan(), proven_optimal=True)

    assert version_reasons(current, replace(a_plan(), proven_optimal=False), USABLE) == ()


def test_the_history_numbers_plans_by_position_oldest_first_and_the_latest_is_current() -> None:
    first, second, third = (a_plan(created_at=NOW + timedelta(hours=hour)) for hour in range(3))
    history = PlanHistory([third, first, second])

    assert [history.version_of(plan.buy_plan_id) for plan in (first, second, third)] == [1, 2, 3]
    assert [history.is_current(plan.buy_plan_id) for plan in (first, second, third)] == [False, False, True]
    assert history.current == third
    assert history.plans == (first, second, third)


def test_plans_created_at_the_same_instant_are_ordered_by_id() -> None:
    low, high = BuyPlanId(uuid.UUID(int=1)), BuyPlanId(uuid.UUID(int=2))
    one = replace(a_plan(), buy_plan_id=high)
    two = replace(a_plan(), buy_plan_id=low)

    history = PlanHistory([one, two])

    assert history.version_of(low) == 1
    assert history.version_of(high) == 2
    assert history.is_current(high)


def test_an_empty_history_has_no_current_plan_and_no_version() -> None:
    history = PlanHistory([])

    assert history.current is None
    assert history.is_current(BuyPlanId.new()) is False
    with pytest.raises(KeyError):
        history.version_of(BuyPlanId.new())


def test_a_plan_that_is_not_in_the_history_has_no_version_and_is_not_current() -> None:
    history = PlanHistory([a_plan()])

    assert history.is_current(BuyPlanId.new()) is False
    with pytest.raises(KeyError):
        history.version_of(BuyPlanId.new())


def test_sao_paulo_times_compare_by_instant_not_by_text() -> None:
    early, late = a_plan(created_at=sao_paulo(20, 9)), a_plan(created_at=sao_paulo(20, 10))

    assert PlanHistory([late, early]).plans == (early, late)
