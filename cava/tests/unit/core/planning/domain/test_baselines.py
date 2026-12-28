from datetime import date, datetime
from decimal import Decimal

import pytest

from cava.core.planning.domain.baselines import Saving, cheapest_per_item_total
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponVerification
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import PlanProblem
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
DEADLINE = date(2027, 1, 15)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
CARD, PIX = PaymentMethod.CARD, PaymentMethod.PIX


def a_line(line_number: int, product: str, quantity: int = 1) -> Line:
    return Line(line_number, product.upper(), Quantity(quantity), (ProductId(product),), False, ())


def an_offer(
    group: OrderGroup,
    product: str,
    price: str,
    method: PaymentMethod = CARD,
    *,
    stock: int | None = None,
    arrives: date | None = None,
) -> Offer:
    return Offer(
        offer_id=OfferId(f"{group.source.lower()}-{product}-{method.value}"),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price)}),
        stock=stock,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=arrives,
    )


def cheapest_total(
    lines: list[Line],
    offers: list[Offer],
    *,
    kabum: tuple[str, str | None] = ("0.00", None),
    pichau: tuple[str, str | None] = ("0.00", None),
    charge: FeeCharge = FeeCharge.PER_ORDER,
    coupons: tuple[Coupon, ...] = (),
    cashback_rules: tuple[CashbackRule, ...] = (),
    deadline: date | None = None,
    uncovered_lines: frozenset[int] = frozenset(),
    most_days_late: int = 0,
) -> Money:
    """The baseline with each source's (shipping fee, free-shipping threshold)."""
    rules = [
        ShippingRule(group, Money.of(fee), None if threshold is None else Money.of(threshold), charge)
        for group, (fee, threshold) in ((KABUM, kabum), (PICHAU, pichau))
    ]
    result = PlanProblem.build(
        lines, offers, rules, planned_at=NOW, coupons=coupons, cashback_rules=cashback_rules, deadline=deadline
    )
    assert isinstance(result, Ok)
    return cheapest_per_item_total(result.value, uncovered_lines, most_days_late)


X_AND_Y = [a_line(1, "x"), a_line(2, "y")]
X_CHEAPER_AT_KABUM = [
    an_offer(KABUM, "x", "100.00"),
    an_offer(PICHAU, "x", "110.00"),
    an_offer(PICHAU, "y", "50.00"),
]


def test_each_item_is_chosen_by_its_unit_price_alone_and_shipping_is_then_charged() -> None:
    baseline = cheapest_total(X_AND_Y, X_CHEAPER_AT_KABUM, kabum=("30.00", None))

    assert baseline == Money.of("180.00")
    assert Saving.against(baseline, Money.of("160.00")) == Saving(Money.of("20.00"), Decimal("11.1"))


@pytest.mark.parametrize(("threshold", "expected"), [("100.00", "150.00"), ("100.01", "180.00")])
def test_an_order_reaching_the_free_shipping_threshold_ships_free(threshold: str, expected: str) -> None:
    assert cheapest_total(X_AND_Y, X_CHEAPER_AT_KABUM, kabum=("30.00", threshold)) == Money.of(expected)


def test_shipping_is_charged_once_for_the_items_of_one_order() -> None:
    offers = [an_offer(KABUM, "x", "100.00"), an_offer(KABUM, "y", "50.00")]

    assert cheapest_total(X_AND_Y, offers, kabum=("30.00", "150.00")) == Money.of("150.00")
    assert cheapest_total(X_AND_Y, offers, kabum=("30.00", "151.00")) == Money.of("180.00")


def test_two_payment_methods_at_one_source_are_two_orders_with_their_own_shipping() -> None:
    offers = [an_offer(KABUM, "x", "100.00", PIX), an_offer(KABUM, "y", "50.00", CARD)]

    # Together they would reach the threshold, but they cannot be one order.
    assert cheapest_total(X_AND_Y, offers, kabum=("30.00", "150.00")) == Money.of("210.00")


def test_a_per_item_fee_is_multiplied_by_every_unit_of_the_order() -> None:
    # AC2.3: the baseline charges per-item fees too.
    offers = [an_offer(KABUM, "x", "100.00"), an_offer(KABUM, "y", "50.00")]

    baseline = cheapest_total(
        [a_line(1, "x", 2), a_line(2, "y", 3)], offers, kabum=("10.00", None), charge=FeeCharge.PER_ITEM
    )

    assert baseline == Money.of("400.00")  # 2 x 100 + 3 x 50 + 5 x 10


def test_a_per_item_fee_is_waived_at_the_threshold_on_the_units_subtotal() -> None:
    offers = [an_offer(KABUM, "x", "100.00"), an_offer(KABUM, "y", "50.00")]
    lines = [a_line(1, "x", 2), a_line(2, "y", 2)]

    # Subtotal is 300.00: exactly at the threshold ships free; one centavo above the items still pays 4 x 10.
    assert cheapest_total(lines, offers, kabum=("10.00", "300.00"), charge=FeeCharge.PER_ITEM) == Money.of("300.00")
    assert cheapest_total(lines, offers, kabum=("10.00", "300.01"), charge=FeeCharge.PER_ITEM) == Money.of("340.00")


def test_units_from_two_offers_of_the_same_order_are_counted_for_the_per_item_fee() -> None:
    line = Line(1, "X", Quantity(3), (ProductId("x"), ProductId("x-pro")), False, ())
    offers = [an_offer(KABUM, "x", "100.00", stock=2), an_offer(KABUM, "x-pro", "101.00", stock=2)]

    baseline = cheapest_total([line], offers, kabum=("10.00", None), charge=FeeCharge.PER_ITEM)

    assert baseline == Money.of("331.00")  # 2 x 100 + 1 x 101 + 3 x 10


def test_per_item_and_per_order_groups_are_charged_by_their_own_rule() -> None:
    offers = [an_offer(KABUM, "x", "100.00"), an_offer(PICHAU, "y", "50.00")]
    lines = [a_line(1, "x", 3), a_line(2, "y", 2)]

    rules = [
        ShippingRule(KABUM, Money.of("10.00"), charge=FeeCharge.PER_ITEM),
        ShippingRule(PICHAU, Money.of("20.00")),
    ]
    result = PlanProblem.build(lines, offers, rules, planned_at=NOW)
    assert isinstance(result, Ok)

    assert cheapest_per_item_total(result.value, frozenset(), 0) == Money.of("450.00")  # 300 + 30 + 100 + 20


def test_a_line_takes_the_next_cheapest_offer_when_the_stock_ends() -> None:
    offers = [an_offer(KABUM, "x", "100.00", stock=2), an_offer(PICHAU, "x", "110.00", stock=9)]

    baseline = cheapest_total([a_line(1, "x", 5)], offers, kabum=("7.00", None), pichau=("9.00", None))

    assert baseline == Money.of("546.00")  # 2 x 100 + 7, and 3 x 110 + 9


def test_lines_sharing_the_cheapest_stock_make_the_baseline_cheaper_than_any_plan() -> None:
    # Each line alone sees the single unit at R$ 100.00; a real plan pays 100.00 + 140.00.
    lines = [Line(number, "X", Quantity(1), (ProductId("x"),), False, ()) for number in (1, 2)]
    offers = [an_offer(KABUM, "x", "100.00", stock=1), an_offer(PICHAU, "x", "140.00")]

    baseline = cheapest_total(lines, offers)

    assert baseline == Money.of("200.00")
    assert Saving.against(baseline, Money.of("240.00")) == Saving(Money.of("-40.00"), Decimal("-20.0"))


def test_coupons_and_cashback_are_not_counted() -> None:
    coupon = Coupon(
        CouponCode("KABUM50"), KABUM, AmountOff(Money.of("50.00")), verification=CouponVerification.VERIFIED
    )
    cashback = CashbackRule("Kabum", "Méliuz", CashbackKind.PORTAL, Decimal(10))

    baseline = cheapest_total(
        [a_line(1, "x")], [an_offer(KABUM, "x", "100.00")], coupons=(coupon,), cashback_rules=(cashback,)
    )

    assert baseline == Money.of("100.00")


@pytest.mark.parametrize(("most_days_late", "expected"), [(0, "300.00"), (2, "200.00"), (4, "200.00"), (5, "100.00")])
def test_an_offer_later_than_the_plan_is_not_in_the_baseline(most_days_late: int, expected: str) -> None:
    offers = [
        an_offer(KABUM, "x", "300.00", arrives=DEADLINE),
        an_offer(PICHAU, "x", "200.00", arrives=date(2027, 1, 17)),
        an_offer(PICHAU, "x", "100.00", PIX, arrives=date(2027, 1, 20)),
    ]

    baseline = cheapest_total([a_line(1, "x")], offers, deadline=DEADLINE, most_days_late=most_days_late)

    assert baseline == Money.of(expected)


def test_only_the_covered_lines_are_in_the_baseline() -> None:
    assert cheapest_total(X_AND_Y, X_CHEAPER_AT_KABUM, uncovered_lines=frozenset({1})) == Money.of("50.00")
    assert cheapest_total(X_AND_Y, X_CHEAPER_AT_KABUM, uncovered_lines=frozenset({1, 2})) == Money.zero()


@pytest.mark.parametrize(
    ("baseline", "real_total", "amount", "percent"),
    [
        ("19980.00", "18022.10", "1957.90", "9.8"),
        ("1000.00", "999.50", "0.50", "0.1"),
        ("1000.00", "999.51", "0.49", "0.0"),
        ("1000.00", "1000.50", "-0.50", "-0.1"),
        ("1000.00", "1000.49", "-0.49", "0.0"),
        ("100.00", "100.00", "0.00", "0.0"),
        ("100.00", "0.00", "100.00", "100.0"),
        ("0.00", "0.00", "0.00", "0.0"),
        ("0.00", "10.00", "-10.00", "0.0"),
    ],
    ids=[
        "the issue",
        "exact half goes up",
        "below half",
        "negative exact half goes away from zero",
        "negative below half has no sign",
        "nothing saved",
        "everything saved",
        "both zero",
        "zero baseline",
    ],
)
def test_the_percent_is_of_the_baseline_and_half_up_to_one_decimal(
    baseline: str, real_total: str, amount: str, percent: str
) -> None:
    saving = Saving.against(Money.of(baseline), Money.of(real_total))

    assert (saving.amount, str(saving.percent)) == (Money.of(amount), percent)
