import uuid
from datetime import date, timedelta
from decimal import Decimal

from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_arrival import RecordArrival
from cava.core.purchasing.application.commands.record_purchase import LimitWarning, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import (
    GetPurchaseStatus,
    PurchaseListNotMarked,
    PurchaseStatusView,
)
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists, PurchaseListView
from cava.core.purchasing.domain.purchase import PurchasedItem
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, Tracking, a_planned_order, a_purchase, sao_paulo


def marked(tracking: Tracking | None = None) -> Tracking:
    world = tracking or Tracking()
    assert isinstance(world.mark.handle(MarkListToBuy(world.list_id, "victor")), Ok)
    return world


def record(world: Tracking, order: int, paid: str, **changes: object) -> None:
    result = world.record.handle(
        RecordPurchase(world.v2.plan_id, order, Money.of(paid), "victor", **changes)  # type: ignore[arg-type]
    )
    assert isinstance(result, Ok), result


def status_of(world: Tracking) -> PurchaseStatusView:
    result = world.status.handle(GetPurchaseStatus(world.list_id))
    assert isinstance(result, Ok)
    return result.value


def lists_of(world: Tracking, *, include_dismissed: bool = False) -> tuple[PurchaseListView, ...]:
    result = world.lists.handle(ListPurchaseLists(include_dismissed))
    assert isinstance(result, Ok)
    return result.value


def test_the_status_of_a_list_that_is_not_marked_is_an_error() -> None:
    world = Tracking()

    assert world.status.handle(GetPurchaseStatus(world.list_id)) == Err(PurchaseListNotMarked(world.list_id))
    assert str(world.list_id) in PurchaseListNotMarked(world.list_id).message


def test_the_status_shows_every_order_of_the_current_plan_not_recorded_at_first() -> None:
    world = marked()

    view = status_of(world)

    assert (view.name, view.status, view.frozen, view.plan_id, view.plan_version) == (
        "Upgrade",
        "to_buy",
        False,
        world.v2.plan_id,
        2,
    )
    assert [(order.order_number, order.source, order.state) for order in view.orders] == [
        (1, "Kabum", "not_recorded"),
        (2, "Pichau", "not_recorded"),
        (3, "Terabyte", "not_recorded"),
    ]
    assert [order.planned_total for order in view.orders] == [
        Money.of("4196.70"),
        Money.of("900.00"),
        Money.of("300.00"),
    ]
    assert view.orders[0].planned_shipping == Money.of("30.00")
    assert view.orders[0].amount_paid is None
    assert view.accuracy.planned == view.accuracy.paid == Money.zero()
    assert (view.accuracy.total_within_target, view.accuracy.shipping_within_target) == (None, None)
    assert (view.accuracy.total_target_percent, view.accuracy.shipping_target_percent) == (
        Decimal("2.00"),
        Decimal("10.00"),
    )


def test_a_recorded_order_shows_what_was_paid_its_deviation_and_its_tracking() -> None:
    world = marked()
    record(world, 1, "4230.00", tracking="BR123", shipping_paid=Money.of("33.00"), placed_at=sao_paulo(27, 9))

    view = status_of(world)

    first, second, _third = view.orders
    assert first.state == "recorded"
    assert (first.amount_paid, first.deviation_amount, first.deviation_percent) == (
        Money.of("4230.00"),
        Money.of("33.30"),
        Decimal("0.79"),
    )
    assert (first.shipping_paid, first.shipping_deviation_amount, first.shipping_deviation_percent) == (
        Money.of("33.00"),
        Money.of("3.00"),
        Decimal("10.00"),
    )
    assert (first.tracking, first.placed_at, first.arrived_on, first.arrival_business_days) == (
        "BR123",
        sao_paulo(27, 9),
        None,
        None,
    )
    assert first.purchase_id is not None
    assert second.state == "not_recorded"
    assert view.frozen is True


def test_the_accuracy_covers_the_recorded_orders_only() -> None:
    world = marked()
    record(world, 1, "4230.00", shipping_paid=Money.of("33.00"))
    record(world, 2, "900.00")

    accuracy = status_of(world).accuracy

    assert (accuracy.planned, accuracy.paid) == (Money.of("5096.70"), Money.of("5130.00"))
    assert (accuracy.deviation_amount, accuracy.deviation_percent) == (Money.of("33.30"), Decimal("0.65"))
    assert accuracy.total_within_target is True
    assert (accuracy.planned_shipping, accuracy.shipping_paid) == (Money.of("30.00"), Money.of("33.00"))
    assert accuracy.shipping_within_target is True


def test_the_accuracy_flags_a_deviation_above_the_targets() -> None:
    world = marked()
    record(world, 2, "950.00", shipping_paid=Money.of("23.00"))

    accuracy = status_of(world).accuracy

    assert accuracy.total_within_target is False
    assert accuracy.shipping_within_target is False


def test_an_arrival_appears_on_the_order() -> None:
    world = marked()
    record(world, 1, "4230.00", placed_at=sao_paulo(18, 9))
    [purchase] = world.purchases.for_list(world.list_id)
    world.arrival.handle(RecordArrival(purchase.purchase_id.value, date(2026, 12, 23), "ana"))

    first = status_of(world).orders[0]

    assert (first.arrived_on, first.arrival_business_days) == (date(2026, 12, 23), 3)


def test_the_warning_shows_on_orders_that_are_not_recorded_with_the_clock_now() -> None:
    listing = "0197aaaa-0000-7000-8000-000000000001"
    world = Tracking(
        orders=(
            a_planned_order(1, items=(PurchasedItem(listing, 1, 1),)),
            a_planned_order(2, source="Pichau", total="900.00", items=(PurchasedItem("other", 2, 1),)),
        ),
        limits={listing: 2},
    )
    marked(world)
    elsewhere = uuid.uuid7()
    world.purchase_lists.add(PurchaseList.mark(elsewhere, "victor", NOW))
    elsewhere_list = world.purchase_lists.get(elsewhere)
    assert elsewhere_list is not None
    world.purchases.add_with_freeze(
        a_purchase(
            shopping_list_id=elsewhere, items=(PurchasedItem(listing, 1, 3),), placed_at=NOW - timedelta(days=30)
        ),
        elsewhere_list,
    )

    first, second = status_of(world).orders

    assert first.warnings == (
        LimitWarning("per_cpf_limit_already_used", listing, 2, 3, (NOW - timedelta(days=30)).date()),
    )
    assert second.warnings == ()


def test_a_recorded_order_shows_no_warnings() -> None:
    listing = "0197aaaa-0000-7000-8000-000000000001"
    world = Tracking(orders=(a_planned_order(1, items=(PurchasedItem(listing, 1, 1),)),), limits={listing: 1})
    marked(world)
    record(world, 1, "4230.00")

    assert status_of(world).orders[0].warnings == ()


def test_the_status_of_a_dismissed_list_keeps_its_purchases_and_says_why() -> None:
    world = marked()
    record(world, 1, "4230.00")
    world.dismiss.handle(DismissPurchaseList(world.list_id, "comprado fora", "victor"))

    view = status_of(world)

    assert (view.status, view.dismissal_reason, view.frozen) == ("dismissed", "comprado fora", True)
    assert view.orders[0].state == "recorded"
    assert view.accuracy.paid == Money.of("4230.00")


def test_the_purchase_lists_show_one_row_per_marked_list_with_the_same_figures() -> None:
    world = marked()
    record(world, 1, "4230.00", shipping_paid=Money.of("33.00"))

    [row] = lists_of(world)

    assert (row.shopping_list_id, row.name, row.status, row.origin) == (world.list_id, "Upgrade", "to_buy", "desktop")
    assert (row.frozen, row.automatically_replannable, row.plan_version) == (True, False, 2)
    assert (row.recorded_orders, row.total_orders) == (1, 3)
    assert (row.planned_total, row.amount_paid, row.deviation_amount, row.deviation_percent) == (
        Money.of("4196.70"),
        Money.of("4230.00"),
        Money.of("33.30"),
        Decimal("0.79"),
    )
    assert row.product_ids == ("p",)
    assert row.marked_at == NOW
    assert row.dismissal_reason is None
    status = status_of(world)
    assert (row.planned_total, row.amount_paid) == (status.accuracy.planned, status.accuracy.paid)


def test_a_list_not_yet_recorded_is_automatically_replannable() -> None:
    world = marked()

    [row] = lists_of(world)

    assert (row.frozen, row.automatically_replannable, row.recorded_orders) == (False, True, 0)
    assert (row.planned_total, row.amount_paid, row.deviation_percent) == (Money.zero(), Money.zero(), None)


def test_the_dismissed_lists_are_left_out_unless_asked_for() -> None:
    world = marked()
    record(world, 1, "4230.00")
    world.dismiss.handle(DismissPurchaseList(world.list_id, "comprado fora", "victor"))

    assert lists_of(world) == ()
    [row] = lists_of(world, include_dismissed=True)
    assert (row.status, row.dismissal_reason, row.automatically_replannable, row.frozen) == (
        "dismissed",
        "comprado fora",
        False,
        True,
    )
    assert row.amount_paid == Money.of("4230.00")


def test_a_list_with_nothing_marked_gives_an_empty_result_and_lists_come_oldest_marked_first() -> None:
    assert lists_of(Tracking()) == ()
    world = marked()
    second = uuid.uuid7()
    world.clock.advance(timedelta(hours=1))
    world.purchase_lists.add(world.purchase_lists.get(world.list_id).mark(second, "victor", world.clock.now()))  # type: ignore[union-attr]

    assert [row.shopping_list_id for row in lists_of(world)] == [world.list_id, second]
