import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest

from cava.core.purchasing.domain.purchase import (
    AccuracyTargets,
    Deviation,
    Purchase,
    PurchasedItem,
    PurchaseId,
    accuracy_of,
)
from cava.core.shared_kernel.money import Money
from tests.purchasing_world import NOW, a_purchase, sao_paulo


def test_the_deviation_is_paid_minus_planned_with_its_percent_half_up() -> None:
    deviation = Deviation.of(Money.of("4196.70"), Money.of("4230.00"))

    assert deviation.amount == Money.of("33.30")
    assert deviation.percent == Decimal("0.79")


@pytest.mark.parametrize(
    ("planned", "paid", "percent"),
    [
        ("100.00", "100.00", "0.00"),
        ("100.00", "99.00", "-1.00"),
        ("200.00", "200.01", "0.01"),  # 0.005 rounds up
        ("200.00", "199.99", "-0.01"),  # -0.005 rounds away from zero (half up on the magnitude)
        ("3.00", "4.00", "33.33"),
        ("3.00", "5.00", "66.67"),
    ],
)
def test_the_percent_keeps_its_sign_and_rounds_to_two_decimals(planned: str, paid: str, percent: str) -> None:
    assert Deviation.of(Money.of(planned), Money.of(paid)).percent == Decimal(percent)


def test_nothing_planned_gives_no_percent() -> None:
    deviation = Deviation.of(Money.zero(), Money.of("10.00"))

    assert (deviation.amount, deviation.percent) == (Money.of("10.00"), None)


def test_recording_stores_the_figures_the_person_gave() -> None:
    purchase = a_purchase(tracking="BR123", shipping_paid="35.00", planned_shipping="30.00", recorded_by="  victor ")

    assert purchase.planned_total == Money.of("4196.70")
    assert purchase.amount_paid == Money.of("4230.00")
    assert (purchase.deviation.amount, purchase.deviation.percent) == (Money.of("33.30"), Decimal("0.79"))
    assert purchase.tracking == "BR123"
    assert purchase.recorded_by == "victor"
    assert purchase.shipping_deviation == Deviation.of(Money.of("30.00"), Money.of("35.00"))
    assert purchase.shipping_deviation is not None
    assert purchase.shipping_deviation.percent == Decimal("16.67")
    assert isinstance(purchase.purchase_id, PurchaseId)
    assert not purchase.is_arrived


def test_a_purchase_without_shipping_paid_has_no_shipping_deviation() -> None:
    purchase = a_purchase()

    assert (purchase.shipping_paid, purchase.shipping_deviation) == (None, None)


def test_a_purchase_below_the_plan_has_a_negative_deviation() -> None:
    purchase = a_purchase(planned_total="100.00", amount_paid="95.00")

    assert (purchase.deviation.amount, purchase.deviation.percent) == (Money.of("-5.00"), Decimal("-5.00"))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"amount_paid": "0.00"}, "amount paid above zero"),
        ({"recorded_by": "  "}, "who recorded"),
        ({"order_number": 0}, "starts at 1"),
        ({"items": ()}, "its items"),
        ({"shipping_paid": "-1.00"}, "between zero and the amount paid"),
        ({"shipping_paid": "5000.00"}, "between zero and the amount paid"),
    ],
)
def test_a_purchase_refuses_what_makes_no_sense(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        a_purchase(**changes)  # type: ignore[arg-type]


def test_a_purchase_refuses_a_naive_time() -> None:
    with pytest.raises(ValueError, match="naive"):
        a_purchase(placed_at=datetime(2026, 12, 20, 10, 0))


def test_the_shipping_paid_may_equal_the_amount_paid_or_be_zero() -> None:
    assert a_purchase(shipping_paid="4230.00").shipping_paid == Money.of("4230.00")
    assert a_purchase(shipping_paid="0.00").shipping_paid == Money.zero()


def test_a_purchased_item_needs_an_offer_and_a_unit() -> None:
    with pytest.raises(ValueError, match="offer id"):
        PurchasedItem(" ", 1, 1)
    with pytest.raises(ValueError, match="at least 1 unit"):
        PurchasedItem("offer", 1, 0)
    assert PurchasedItem("offer", None, 2).line_number is None


def test_the_arrival_is_added_once_and_the_rest_stays() -> None:
    purchase = a_purchase(tracking="BR123")

    arrived = purchase.with_arrival(date(2026, 12, 23), 3, " ana ", sao_paulo(23))

    assert (arrived.arrived_on, arrived.arrival_business_days, arrived.arrival_recorded_by) == (
        date(2026, 12, 23),
        3,
        "ana",
    )
    assert arrived.is_arrived
    assert arrived.arrival_recorded_at == sao_paulo(23)
    assert (arrived.purchase_id, arrived.amount_paid, arrived.tracking) == (
        purchase.purchase_id,
        purchase.amount_paid,
        purchase.tracking,
    )


def test_an_arrival_cannot_take_negative_days() -> None:
    with pytest.raises(ValueError, match="negative"):
        a_purchase().with_arrival(date(2026, 12, 23), -1, "ana", NOW)


def test_purchase_ids_are_unique_and_ordered_by_creation() -> None:
    first, second = PurchaseId.new(), PurchaseId.new()

    assert first != second
    assert first < second
    assert isinstance(first.value, uuid.UUID)


def test_the_accuracy_sums_the_recorded_purchases() -> None:
    purchases = [
        a_purchase(planned_total="4196.70", amount_paid="4230.00"),
        a_purchase(order_number=2, source="Pichau", planned_total="803.30", amount_paid="800.00"),
    ]

    accuracy = accuracy_of(purchases)

    assert (accuracy.planned, accuracy.paid) == (Money.of("5000.00"), Money.of("5030.00"))
    assert accuracy.deviation == Deviation(Money.of("30.00"), Decimal("0.60"))
    assert accuracy.total_within_target is True
    assert (accuracy.planned_shipping, accuracy.shipping_paid, accuracy.shipping_deviation) == (None, None, None)
    assert accuracy.shipping_within_target is None


def test_nothing_recorded_gives_an_empty_accuracy_without_flags() -> None:
    accuracy = accuracy_of([])

    assert (accuracy.planned, accuracy.paid) == (Money.zero(), Money.zero())
    assert accuracy.deviation == Deviation(Money.zero(), None)
    assert (accuracy.total_within_target, accuracy.shipping_within_target) == (None, None)


@pytest.mark.parametrize(
    ("paid", "within"),
    [("1020.00", True), ("1020.11", False), ("980.00", True), ("979.89", False)],
)
def test_the_total_target_is_two_percent_inclusive_in_both_directions(paid: str, within: bool) -> None:
    accuracy = accuracy_of([a_purchase(planned_total="1000.00", amount_paid=paid)])

    assert accuracy.total_within_target is within


@pytest.mark.parametrize(("paid", "within"), [("33.00", True), ("33.01", False), ("27.00", True), ("26.99", False)])
def test_the_shipping_target_is_ten_percent_inclusive(paid: str, within: bool) -> None:
    purchase = a_purchase(planned_shipping="30.00", shipping_paid=paid)

    assert accuracy_of([purchase]).shipping_within_target is within


def test_the_shipping_figures_cover_only_the_purchases_that_said_what_they_paid() -> None:
    purchases = [
        a_purchase(planned_shipping="30.00", shipping_paid="33.00"),
        a_purchase(order_number=2, planned_shipping="50.00"),
    ]

    accuracy = accuracy_of(purchases)

    assert (accuracy.planned_shipping, accuracy.shipping_paid) == (Money.of("30.00"), Money.of("33.00"))
    assert accuracy.shipping_deviation == Deviation(Money.of("3.00"), Decimal("10.00"))


def test_the_flags_follow_the_targets_that_are_given() -> None:
    purchases = [a_purchase(planned_total="1000.00", amount_paid="1050.00")]

    assert accuracy_of(purchases).total_within_target is False
    assert accuracy_of(purchases, AccuracyTargets(Decimal("5.00"), Decimal("10.00"))).total_within_target is True


def test_the_default_targets_are_the_figures_of_the_validation() -> None:
    targets = AccuracyTargets()

    assert (targets.total_percent, targets.shipping_percent) == (Decimal("2.00"), Decimal("10.00"))


def test_a_zero_planned_total_gives_no_flag() -> None:
    purchase = Purchase.record(
        shopping_list_id=uuid.uuid7(),
        plan_id=uuid.uuid7(),
        order_number=1,
        source="Kabum",
        seller=None,
        planned_total=Money.zero(),
        planned_shipping=Money.zero(),
        amount_paid=Money.of("10.00"),
        placed_at=NOW,
        recorded_at=NOW,
        recorded_by="victor",
        items=[PurchasedItem("offer", 1, 1)],
    )

    assert accuracy_of([purchase]).total_within_target is None
