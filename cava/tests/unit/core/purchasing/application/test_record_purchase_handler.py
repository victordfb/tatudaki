import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_purchase import (
    CouponUseResult,
    LimitWarning,
    ListNotMarkedToBuy,
    OrderAlreadyRecorded,
    OrderNotFound,
    PlacedInTheFuture,
    PlanNotFound,
    PlanSuperseded,
    PurchaseRecorded,
    RecordPurchase,
)
from cava.core.purchasing.application.handlers.record_purchase_handler import RecordPurchaseHandler
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.purchasing.domain.purchase import PurchasedItem
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.purchasing.infrastructure.in_memory import InMemoryPlannedPlans
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, Tracking, a_planned_order, a_planned_plan, a_purchase, sao_paulo


def marked() -> Tracking:
    tracking = Tracking()
    assert isinstance(tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor")), Ok)
    return tracking


def record(world: Tracking, /, order: int = 1, paid: str = "4230.00", **changes: object) -> RecordPurchase:
    return RecordPurchase(world.v2.plan_id, order, Money.of(paid), "victor", **changes)  # type: ignore[arg-type]


def recorded(world: Tracking, command: RecordPurchase) -> PurchaseRecorded:
    result = world.record.handle(command)
    assert isinstance(result, Ok), result
    return result.value


def test_recording_order_one_stores_the_purchase_with_its_deviation_and_freezes_the_list() -> None:
    tracking = marked()

    result = recorded(tracking, record(tracking, tracking="BR123"))

    assert result.planned_total == Money.of("4196.70")
    assert result.amount_paid == Money.of("4230.00")
    assert result.deviation_amount == Money.of("33.30")
    assert result.deviation_percent == Decimal("0.79")
    assert (result.tracking, result.placed_at, result.recorded_at, result.recorded_by) == (
        "BR123",
        NOW,
        NOW,
        "victor",
    )
    assert (result.plan_id, result.order_number, result.shopping_list_id) == (
        tracking.v2.plan_id,
        1,
        tracking.list_id,
    )
    assert result.frozen_at == NOW
    assert result.replayed is False
    [stored] = tracking.purchases.for_list(tracking.list_id)
    assert stored.purchase_id.value == result.purchase_id
    purchase_list = tracking.purchase_lists.get(tracking.list_id)
    assert purchase_list is not None
    assert purchase_list.frozen_at == NOW


def test_the_planned_amount_is_the_pay_now_total_of_the_order() -> None:
    tracking = marked()

    result = recorded(tracking, record(tracking, order=2, paid="900.00"))

    assert (result.planned_total, result.planned_shipping, result.deviation_amount) == (
        Money.of("900.00"),
        Money.of("20.00"),
        Money.zero(),
    )
    assert result.deviation_percent == Decimal("0.00")


def test_the_snapshot_keeps_the_group_and_the_items_of_the_order() -> None:
    items = (PurchasedItem("kabum-ryzen", 1, 1), PurchasedItem("kabum-cooler", None, 2))
    tracking = Tracking(orders=(a_planned_order(1, seller="Loja X", items=items),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    recorded(tracking, record(tracking))

    [stored] = tracking.purchases.for_list(tracking.list_id)
    assert (stored.source, stored.seller, stored.items) == ("Kabum", "Loja X", items)
    assert stored.planned_shipping == Money.of("30.00")


def test_the_first_record_freezes_and_the_next_one_keeps_the_first_time() -> None:
    tracking = marked()
    recorded(tracking, record(tracking))
    tracking.clock.advance(timedelta(days=2))

    second = recorded(tracking, record(tracking, order=2, paid="900.00"))

    assert second.frozen_at == NOW
    purchase_list = tracking.purchase_lists.get(tracking.list_id)
    assert purchase_list is not None
    assert purchase_list.frozen_at == NOW
    assert len(tracking.purchases.for_list(tracking.list_id)) == 2


def test_placed_at_defaults_to_now_and_may_be_earlier_or_exactly_now() -> None:
    tracking = marked()

    earlier = recorded(tracking, record(tracking, placed_at=sao_paulo(20, 9)))
    exactly_now = recorded(tracking, record(tracking, order=2, paid="900.00", placed_at=NOW))

    assert earlier.placed_at == sao_paulo(20, 9)
    assert exactly_now.placed_at == NOW


def test_an_order_placed_in_the_future_is_refused() -> None:
    tracking = marked()
    future = NOW + timedelta(seconds=1)

    result = tracking.record.handle(record(tracking, placed_at=future))

    assert result == Err(PlacedInTheFuture(future))
    assert tracking.purchases.for_list(tracking.list_id) == ()
    assert future.isoformat() in PlacedInTheFuture(future).message


def test_a_placed_time_without_a_timezone_is_refused() -> None:
    tracking = marked()

    result = tracking.record.handle(record(tracking, placed_at=NOW.replace(tzinfo=None)))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)


@pytest.mark.parametrize(
    "changes",
    [
        {"paid": "0.00"},
        {"paid": "-1.00"},
        {"shipping_paid": Money.of("-0.01")},
        {"shipping_paid": Money.of("4230.01")},
        {"order": 0},
        {"coupon_codes": ("",)},
        {"coupon_codes": ("  ",)},
        {"coupon_codes": ("TA TU",)},
        {"coupon_codes": ("TATU10", "tatu10")},
    ],
)
def test_invalid_data_is_refused_and_nothing_is_stored(changes: dict[str, object]) -> None:
    tracking = marked()

    result = tracking.record.handle(record(tracking, **changes))  # type: ignore[arg-type]

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)
    assert tracking.purchases.for_list(tracking.list_id) == ()
    purchase_list = tracking.purchase_lists.get(tracking.list_id)
    assert purchase_list is not None
    assert not purchase_list.is_frozen


def test_only_a_named_person_records() -> None:
    tracking = marked()

    result = tracking.record.handle(RecordPurchase(tracking.v2.plan_id, 1, Money.of("10.00"), "   "))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)


def test_the_shipping_paid_may_be_zero_or_the_whole_amount_and_gives_the_shipping_deviation() -> None:
    tracking = marked()

    zero = recorded(tracking, record(tracking, shipping_paid=Money.zero()))
    whole = recorded(tracking, record(tracking, order=2, paid="900.00", shipping_paid=Money.of("900.00")))

    assert (zero.shipping_deviation_amount, zero.shipping_deviation_percent) == (Money.of("-30.00"), Decimal("-100.00"))
    assert whole.shipping_deviation_amount == Money.of("880.00")


def test_the_shipping_deviation_is_only_given_with_the_shipping_paid() -> None:
    tracking = marked()

    without = recorded(tracking, record(tracking))
    with_shipping = recorded(tracking, record(tracking, order=2, paid="910.00", shipping_paid=Money.of("22.00")))

    assert (without.shipping_paid, without.shipping_deviation_amount, without.shipping_deviation_percent) == (
        None,
        None,
        None,
    )
    assert (with_shipping.shipping_deviation_amount, with_shipping.shipping_deviation_percent) == (
        Money.of("2.00"),
        Decimal("10.00"),
    )


def test_the_tracking_is_trimmed_and_a_blank_one_is_stored_as_none() -> None:
    tracking = marked()

    padded = recorded(tracking, record(tracking, tracking="  BR123  "))
    blank = recorded(tracking, record(tracking, order=2, paid="900.00", tracking="   "))

    assert padded.tracking == "BR123"
    assert blank.tracking is None


def test_a_plan_that_does_not_exist_is_refused() -> None:
    tracking = marked()
    unknown = uuid.uuid7()

    result = tracking.record.handle(RecordPurchase(unknown, 1, Money.of("10.00"), "victor"))

    assert result == Err(PlanNotFound(unknown))


def test_only_the_latest_plan_can_be_recorded() -> None:
    tracking = marked()

    result = tracking.record.handle(RecordPurchase(tracking.v1.plan_id, 1, Money.of("4000.00"), "victor"))

    assert result == Err(PlanSuperseded(tracking.v1.plan_id, tracking.v2.plan_id))
    assert str(tracking.v2.plan_id) in PlanSuperseded(tracking.v1.plan_id, tracking.v2.plan_id).message


def test_an_order_that_the_plan_does_not_have_is_refused() -> None:
    tracking = marked()

    result = tracking.record.handle(record(tracking, order=4))

    assert result == Err(OrderNotFound(tracking.v2.plan_id, 4))
    assert "no order 4" in OrderNotFound(tracking.v2.plan_id, 4).message


def test_a_plan_without_orders_gives_order_not_found() -> None:
    tracking = Tracking(orders=())
    assert isinstance(tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor")), Ok)

    result = tracking.record.handle(RecordPurchase(tracking.v2.plan_id, 1, Money.of("10.00"), "victor"))

    assert result == Err(OrderNotFound(tracking.v2.plan_id, 1))


def test_a_list_that_is_not_marked_cannot_be_recorded() -> None:
    tracking = Tracking()

    result = tracking.record.handle(record(tracking))

    assert result == Err(ListNotMarkedToBuy(tracking.list_id))
    assert tracking.list_id.hex[:0] == ""
    assert str(tracking.list_id) in ListNotMarkedToBuy(tracking.list_id).message


def test_a_dismissed_list_cannot_be_recorded() -> None:
    tracking = marked()
    tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "comprado fora", "victor"))

    result = tracking.record.handle(record(tracking))

    assert result == Err(ListDismissed(tracking.list_id))
    assert tracking.purchases.for_list(tracking.list_id) == ()


def test_an_order_recorded_with_other_data_is_refused_and_nothing_changes() -> None:
    tracking = marked()
    first = recorded(tracking, record(tracking, tracking="BR123"))

    different_amount = tracking.record.handle(record(tracking, paid="4000.00", tracking="BR123"))
    different_tracking = tracking.record.handle(record(tracking, tracking="BR999"))
    different_shipping = tracking.record.handle(record(tracking, tracking="BR123", shipping_paid=Money.of("1.00")))

    for result in (different_amount, different_tracking, different_shipping):
        assert result == Err(OrderAlreadyRecorded(first.purchase_id))
    [stored] = tracking.purchases.for_list(tracking.list_id)
    assert (stored.amount_paid, stored.tracking) == (Money.of("4230.00"), "BR123")
    assert str(first.purchase_id) in OrderAlreadyRecorded(first.purchase_id).message


def test_the_same_record_again_returns_the_stored_purchase_as_a_replay() -> None:
    tracking = marked()
    command = record(tracking, tracking="BR123", placed_at=sao_paulo(27, 9), coupon_codes=("tatu10",))
    first = recorded(tracking, command)
    tracking.clock.advance(timedelta(hours=3))

    replay = recorded(tracking, command)

    assert replay.replayed is True
    assert replay.purchase_id == first.purchase_id
    assert replay.recorded_at == first.recorded_at == NOW
    assert replay.frozen_at == NOW
    assert len(tracking.purchases.for_list(tracking.list_id)) == 1


def test_a_replay_that_leaves_out_the_placed_time_and_the_codes_is_still_a_replay() -> None:
    tracking = marked()
    first = recorded(tracking, record(tracking, placed_at=sao_paulo(27, 9), coupon_codes=("TATU10",)))

    replay = recorded(tracking, record(tracking))

    assert (replay.replayed, replay.purchase_id) == (True, first.purchase_id)


def test_a_replay_with_another_placed_time_or_other_codes_is_refused() -> None:
    tracking = marked()
    first = recorded(tracking, record(tracking, placed_at=sao_paulo(27, 9), coupon_codes=("TATU10",)))

    other_time = tracking.record.handle(record(tracking, placed_at=sao_paulo(27, 10), coupon_codes=("TATU10",)))
    other_codes = tracking.record.handle(record(tracking, placed_at=sao_paulo(27, 9), coupon_codes=("OUTRO",)))

    assert other_time == other_codes == Err(OrderAlreadyRecorded(first.purchase_id))


def test_an_exact_carry_over_of_a_recorded_order_counts_as_recorded_in_the_new_plan() -> None:
    tracking = marked()
    first = recorded(tracking, record(tracking, tracking="BR123"))
    carried_orders = (tracking.orders[0], a_planned_order(2, source="Pichau", total="850.00", shipping="20.00"))
    v3 = a_planned_plan(tracking.list_id, 3, *carried_orders, created_at=sao_paulo(29))
    tracking.planned_plans = InMemoryPlannedPlans((tracking.v1, tracking.v2, v3), (tracking.info,))
    tracking.record = RecordPurchaseHandler(
        tracking.purchase_lists,
        tracking.purchases,
        tracking.planned_plans,
        tracking.coupon_use,
        tracking.limits,
        tracking.clock,
    )

    again = tracking.record.handle(RecordPurchase(v3.plan_id, 1, Money.of("1.00"), "victor"))
    other = tracking.record.handle(RecordPurchase(v3.plan_id, 2, Money.of("850.00"), "victor"))

    assert again == Err(OrderAlreadyRecorded(first.purchase_id))
    assert isinstance(other, Ok)


def test_the_coupons_default_to_those_the_plan_applied() -> None:
    order = a_planned_order(1, coupon_codes=("TATU10", "FRETE"))
    tracking = Tracking(orders=(order,))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = recorded(tracking, record(tracking, placed_at=sao_paulo(20)))

    assert result.coupon_codes == ("TATU10", "FRETE")
    assert result.coupon_results == (CouponUseResult("TATU10", "verified"), CouponUseResult("FRETE", "verified"))
    assert [call[2] for call in tracking.coupon_use.calls] == ["TATU10", "FRETE"]


def test_the_codes_the_person_gives_replace_the_planned_ones_and_are_upper_cased() -> None:
    tracking = Tracking(orders=(a_planned_order(1, coupon_codes=("TATU10",)),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = recorded(tracking, record(tracking, coupon_codes=(" pich5 ",)))

    assert result.coupon_codes == ("PICH5",)
    assert [call[2] for call in tracking.coupon_use.calls] == ["PICH5"]


def test_an_empty_list_of_codes_means_none_were_used() -> None:
    tracking = Tracking(orders=(a_planned_order(1, coupon_codes=("TATU10",)),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = recorded(tracking, record(tracking, coupon_codes=()))

    assert result.coupon_codes == ()
    assert result.coupon_results == ()
    assert tracking.coupon_use.calls == []


def test_a_coupon_is_verified_by_group_instant_person_and_a_note_with_the_purchase() -> None:
    tracking = Tracking(orders=(a_planned_order(1, seller="Loja X", coupon_codes=("TATU10",)),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = recorded(tracking, record(tracking, placed_at=sao_paulo(20)))

    assert tracking.coupon_use.calls == [
        ("Kabum", "Loja X", "TATU10", sao_paulo(20), "victor", f"purchase {result.purchase_id}")
    ]


@pytest.mark.parametrize("outcome", list(CouponUseOutcome))
def test_each_outcome_of_a_coupon_is_reported(outcome: CouponUseOutcome) -> None:
    tracking = Tracking(orders=(a_planned_order(1, coupon_codes=("TATU10",)),), outcomes={"TATU10": outcome})
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = recorded(tracking, record(tracking))

    assert [(result.code, result.outcome) for result in result.coupon_results] == [("TATU10", outcome.value)]


def test_a_failing_coupon_step_never_fails_or_undoes_the_record() -> None:
    class Exploding:
        def verify(self, *arguments: object) -> CouponUseOutcome:
            raise RuntimeError("discounts is down")

    tracking = Tracking(orders=(a_planned_order(1, coupon_codes=("TATU10", "OTHER")),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.record = RecordPurchaseHandler(
        tracking.purchase_lists,
        tracking.purchases,
        tracking.planned_plans,
        Exploding(),
        tracking.limits,
        tracking.clock,
    )

    result = recorded(tracking, record(tracking))

    assert result.coupon_results == (CouponUseResult("TATU10", "failed"), CouponUseResult("OTHER", "failed"))
    assert len(tracking.purchases.for_list(tracking.list_id)) == 1


def test_a_replay_runs_the_coupon_step_again() -> None:
    tracking = Tracking(orders=(a_planned_order(1, coupon_codes=("TATU10",)),))
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    recorded(tracking, record(tracking))

    recorded(tracking, record(tracking))

    assert len(tracking.coupon_use.calls) == 2


def test_the_warning_names_a_limited_listing_that_another_recent_purchase_bought() -> None:
    listing = "0197aaaa-0000-7000-8000-000000000001"
    tracking = Tracking(orders=(a_planned_order(1, items=(PurchasedItem(listing, 1, 1),)),), limits={listing: 1})
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    other_list = uuid.uuid7()
    tracking.purchase_lists.add(PurchaseList.mark(other_list, "victor", NOW))
    older = a_purchase(shopping_list_id=other_list, items=(PurchasedItem(listing, 1, 1),), placed_at=sao_paulo(10, 9))
    tracking.purchases.add_with_freeze(older, tracking.purchase_lists.get(other_list))  # type: ignore[arg-type]

    result = recorded(tracking, record(tracking, placed_at=sao_paulo(27)))

    assert result.warnings == (LimitWarning("per_cpf_limit_already_used", listing, 1, 1, sao_paulo(10).date()),)


def test_the_warning_ignores_the_purchase_just_recorded_and_those_outside_the_window() -> None:
    listing = "0197aaaa-0000-7000-8000-000000000001"
    tracking = Tracking(orders=(a_planned_order(1, items=(PurchasedItem(listing, 1, 1),)),), limits={listing: 1})
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    other_list = uuid.uuid7()
    tracking.purchase_lists.add(PurchaseList.mark(other_list, "victor", NOW))
    old = a_purchase(
        shopping_list_id=other_list, items=(PurchasedItem(listing, 1, 1),), placed_at=sao_paulo(1, 9, month=11)
    )
    tracking.purchases.add_with_freeze(old, tracking.purchase_lists.get(other_list))  # type: ignore[arg-type]

    result = recorded(tracking, record(tracking))

    assert result.warnings == ()


def test_a_listing_without_a_limit_gives_no_warning_at_record_time() -> None:
    listing = "0197aaaa-0000-7000-8000-000000000001"
    tracking = Tracking(orders=(a_planned_order(1, items=(PurchasedItem(listing, 1, 1),)),), limits={listing: 1})
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert recorded(tracking, record(tracking)).warnings == ()
