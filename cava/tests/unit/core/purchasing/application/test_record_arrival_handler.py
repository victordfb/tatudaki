import uuid
from datetime import date, timedelta

import pytest

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_arrival import (
    ArrivalAlreadyRecorded,
    ArrivalRecorded,
    InvalidArrival,
    PurchaseNotFound,
    RecordArrival,
)
from cava.core.purchasing.application.commands.record_purchase import RecordPurchase
from cava.core.purchasing.domain.purchase import PurchaseId
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import Tracking, sao_paulo


def purchased(placed_at_day: int = 18, now_day: int = 28) -> tuple[Tracking, uuid.UUID]:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.clock.set(sao_paulo(now_day))
    result = tracking.record.handle(
        RecordPurchase(tracking.v2.plan_id, 1, Money.of("4230.00"), "victor", placed_at=sao_paulo(placed_at_day, 9))
    )
    assert isinstance(result, Ok)
    return tracking, result.value.purchase_id


def test_an_arrival_stores_the_date_and_the_business_days_from_the_placed_date() -> None:
    tracking, purchase_id = purchased(placed_at_day=18)  # a Friday

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 23), " ana "))

    assert result == Ok(ArrivalRecorded(purchase_id, date(2026, 12, 23), 3))  # Mon 21, Tue 22, Wed 23
    stored = tracking.purchases.get(PurchaseId(purchase_id))
    assert stored is not None
    assert (stored.arrived_on, stored.arrival_business_days, stored.arrival_recorded_by) == (
        date(2026, 12, 23),
        3,
        "ana",
    )
    assert stored.arrival_recorded_at == sao_paulo(28)


def test_arriving_the_day_it_was_placed_takes_no_business_days() -> None:
    tracking, purchase_id = purchased(placed_at_day=18)

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 18), "ana"))

    assert result == Ok(ArrivalRecorded(purchase_id, date(2026, 12, 18), 0))


def test_arriving_today_is_allowed_and_a_weekend_arrival_counts_up_to_the_next_business_day() -> None:
    tracking, purchase_id = purchased(placed_at_day=18, now_day=20)

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 20), "ana"))  # a Sunday

    assert result == Ok(ArrivalRecorded(purchase_id, date(2026, 12, 20), 1))


def test_the_placed_date_is_the_sao_paulo_date_of_the_placed_instant() -> None:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    late_evening = sao_paulo(17, 23, 30)
    recorded = tracking.record.handle(
        RecordPurchase(tracking.v2.plan_id, 1, Money.of("4230.00"), "victor", placed_at=late_evening)
    )
    assert isinstance(recorded, Ok)

    result = tracking.arrival.handle(RecordArrival(recorded.value.purchase_id, date(2026, 12, 18), "ana"))

    assert result == Ok(ArrivalRecorded(recorded.value.purchase_id, date(2026, 12, 18), 1))


def test_an_arrival_before_the_placed_date_is_refused() -> None:
    tracking, purchase_id = purchased(placed_at_day=18)

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 17), "ana"))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidArrival)
    assert "before it was placed" in result.error.message
    stored = tracking.purchases.get(PurchaseId(purchase_id))
    assert stored is not None
    assert not stored.is_arrived


def test_an_arrival_after_today_is_refused() -> None:
    tracking, purchase_id = purchased(now_day=28)

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 29), "ana"))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidArrival)
    assert "after today" in result.error.message


def test_the_arrival_is_recorded_once() -> None:
    tracking, purchase_id = purchased()
    tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 23), "ana"))
    tracking.clock.advance(timedelta(days=1))

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 24), "ana"))

    assert result == Err(ArrivalAlreadyRecorded(purchase_id))
    stored = tracking.purchases.get(PurchaseId(purchase_id))
    assert stored is not None
    assert stored.arrived_on == date(2026, 12, 23)
    assert str(purchase_id) in ArrivalAlreadyRecorded(purchase_id).message


def test_an_unknown_purchase_is_not_found() -> None:
    tracking = Tracking()
    unknown = uuid.uuid7()

    assert tracking.arrival.handle(RecordArrival(unknown, date(2026, 12, 23), "ana")) == Err(PurchaseNotFound(unknown))
    assert str(unknown) in PurchaseNotFound(unknown).message


@pytest.mark.parametrize("who", ["", "  "])
def test_a_person_is_needed_for_an_arrival(who: str) -> None:
    tracking, purchase_id = purchased()

    result = tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 23), who))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)


def test_an_arrival_does_not_change_the_recorded_figures_or_the_freeze() -> None:
    tracking, purchase_id = purchased()
    before = tracking.purchases.get(PurchaseId(purchase_id))
    assert before is not None

    tracking.arrival.handle(RecordArrival(purchase_id, date(2026, 12, 23), "ana"))

    after = tracking.purchases.get(PurchaseId(purchase_id))
    assert after is not None
    assert (after.amount_paid, after.deviation, after.placed_at, after.planned_total) == (
        before.amount_paid,
        before.deviation,
        before.placed_at,
        before.planned_total,
    )
