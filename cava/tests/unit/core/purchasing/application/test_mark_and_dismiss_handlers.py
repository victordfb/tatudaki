import uuid
from datetime import timedelta

import pytest

from cava.core.purchasing.application.commands.dismiss_purchase_list import (
    AlreadyDismissed,
    DismissPurchaseList,
    PurchaseListDismissed,
    PurchaseListNotFound,
)
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import (
    ListHasNoPlan,
    ListMarkedToBuy,
    MarkListToBuy,
    QuoteListCannotBeBought,
)
from cava.core.purchasing.domain.purchase_list import PurchaseListStatus
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, Tracking


def test_marking_a_saved_list_makes_a_desktop_purchase_list_at_its_latest_plan() -> None:
    tracking = Tracking()

    result = tracking.mark.handle(MarkListToBuy(tracking.list_id, " victor "))

    assert result == Ok(ListMarkedToBuy(tracking.list_id, tracking.v2.plan_id, 2, NOW, "victor", False, "desktop"))
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert (stored.status, stored.origin.value, stored.marked_at, stored.marked_by) == (
        PurchaseListStatus.TO_BUY,
        "desktop",
        NOW,
        "victor",
    )
    assert stored.frozen_at is None


def test_marking_again_changes_nothing_and_returns_the_same_data() -> None:
    tracking = Tracking()
    first = tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.clock.advance(timedelta(days=1))

    again = tracking.mark.handle(MarkListToBuy(tracking.list_id, "ana"))

    assert again == first
    assert len(tracking.purchase_lists.list_all()) == 1
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert (stored.marked_at, stored.marked_by) == (NOW, "victor")


def test_a_list_with_a_single_plan_can_be_marked_and_it_is_version_one() -> None:
    tracking = Tracking(versions=1)

    result = tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert isinstance(result, Ok)
    assert (result.value.plan_id, result.value.plan_version) == (tracking.v1.plan_id, 1)


def test_an_unknown_list_is_not_found() -> None:
    tracking = Tracking()
    unknown = uuid.uuid7()

    assert tracking.mark.handle(MarkListToBuy(unknown, "victor")) == Err(ListNotFound(unknown))
    assert tracking.purchase_lists.list_all() == ()


def test_a_quote_list_cannot_be_bought() -> None:
    tracking = Tracking(mode="quote")

    result = tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert result == Err(QuoteListCannotBeBought(tracking.list_id))
    assert tracking.purchase_lists.list_all() == ()


def test_a_list_without_a_plan_cannot_be_marked() -> None:
    tracking = Tracking(versions=0)

    assert tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor")) == Err(ListHasNoPlan(tracking.list_id))


@pytest.mark.parametrize("who", ["", "   "])
def test_a_blank_person_is_refused(who: str) -> None:
    tracking = Tracking()

    result = tracking.mark.handle(MarkListToBuy(tracking.list_id, who))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)
    assert tracking.purchase_lists.list_all() == ()


def test_a_dismissed_list_is_never_marked_again() -> None:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "comprado fora", "victor"))

    result = tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert result == Err(ListDismissed(tracking.list_id))
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert stored.is_dismissed


def test_the_error_messages_name_the_list() -> None:
    list_id = uuid.uuid7()

    for error in (
        ListNotFound(list_id),
        QuoteListCannotBeBought(list_id),
        ListHasNoPlan(list_id),
        ListDismissed(list_id),
        PurchaseListNotFound(list_id),
        AlreadyDismissed(list_id),
    ):
        assert str(list_id) in error.message
    assert InvalidPurchaseRequest("because").message == "because"


def test_dismissing_a_marked_list_keeps_the_reason_the_person_and_the_time() -> None:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.clock.advance(timedelta(hours=2))

    result = tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "  comprado fora ", " ana "))

    assert result == Ok(PurchaseListDismissed(tracking.list_id, "comprado fora", "ana", NOW + timedelta(hours=2)))
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert (stored.status, stored.dismissal_reason, stored.dismissed_by) == (
        PurchaseListStatus.DISMISSED,
        "comprado fora",
        "ana",
    )
    assert stored.dismissed_at == NOW + timedelta(hours=2)


@pytest.mark.parametrize(("reason", "who"), [("", "victor"), ("   ", "victor"), ("comprado fora", ""), ("x", "  ")])
def test_a_dismissal_needs_a_reason_and_a_person(reason: str, who: str) -> None:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))

    result = tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, reason, who))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidPurchaseRequest)
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert not stored.is_dismissed


def test_a_list_that_is_not_marked_cannot_be_dismissed() -> None:
    tracking = Tracking()

    result = tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "comprado fora", "victor"))

    assert result == Err(PurchaseListNotFound(tracking.list_id))


def test_a_dismissal_is_final() -> None:
    tracking = Tracking()
    tracking.mark.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "comprado fora", "victor"))

    again = tracking.dismiss.handle(DismissPurchaseList(tracking.list_id, "outra razão", "ana"))

    assert again == Err(AlreadyDismissed(tracking.list_id))
    stored = tracking.purchase_lists.get(tracking.list_id)
    assert stored is not None
    assert stored.dismissal_reason == "comprado fora"
