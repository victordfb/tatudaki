import uuid
from datetime import datetime

import pytest

from cava.core.purchasing.domain.purchase_list import PurchaseList, PurchaseListOrigin, PurchaseListStatus
from tests.purchasing_world import NOW, sao_paulo

LIST_ID = uuid.uuid7()


def test_marking_makes_a_desktop_list_to_buy_that_is_not_frozen() -> None:
    marked = PurchaseList.mark(LIST_ID, " victor ", NOW)

    assert marked.status is PurchaseListStatus.TO_BUY
    assert marked.origin is PurchaseListOrigin.DESKTOP
    assert (marked.marked_at, marked.marked_by) == (NOW, "victor")
    assert not marked.is_frozen
    assert not marked.is_dismissed
    assert marked.automatically_replannable


def test_the_only_origin_is_desktop_and_the_values_are_stable() -> None:
    assert [origin.value for origin in PurchaseListOrigin] == ["desktop"]
    assert [status.value for status in PurchaseListStatus] == ["to_buy", "dismissed"]


def test_freezing_sets_the_time_and_stops_the_automatic_replan() -> None:
    frozen = PurchaseList.mark(LIST_ID, "victor", NOW).freeze(sao_paulo(29))

    assert frozen.frozen_at == sao_paulo(29)
    assert frozen.is_frozen
    assert not frozen.automatically_replannable


def test_freezing_again_keeps_the_first_time() -> None:
    frozen = PurchaseList.mark(LIST_ID, "victor", NOW).freeze(sao_paulo(29))

    assert frozen.freeze(sao_paulo(30)).frozen_at == sao_paulo(29)


def test_dismissing_keeps_the_reason_the_person_and_the_time_and_stays_frozen() -> None:
    frozen = PurchaseList.mark(LIST_ID, "victor", NOW).freeze(sao_paulo(29))

    dismissed = frozen.dismiss("  comprado fora ", " ana ", sao_paulo(30))

    assert dismissed.status is PurchaseListStatus.DISMISSED
    assert dismissed.is_dismissed
    assert (dismissed.dismissal_reason, dismissed.dismissed_by, dismissed.dismissed_at) == (
        "comprado fora",
        "ana",
        sao_paulo(30),
    )
    assert dismissed.frozen_at == sao_paulo(29)
    assert not dismissed.automatically_replannable


def test_a_list_needs_to_say_who_marked_it() -> None:
    with pytest.raises(ValueError, match="who marked"):
        PurchaseList.mark(LIST_ID, "  ", NOW)


def test_a_list_refuses_a_naive_instant() -> None:
    with pytest.raises(ValueError, match="naive"):
        PurchaseList.mark(LIST_ID, "victor", datetime(2026, 12, 28, 10, 0))


def test_a_dismissal_is_complete_or_absent() -> None:
    marked = PurchaseList.mark(LIST_ID, "victor", NOW)

    with pytest.raises(ValueError, match="exactly when it is dismissed"):
        PurchaseList(LIST_ID, PurchaseListStatus.DISMISSED, PurchaseListOrigin.DESKTOP, NOW, "victor")
    with pytest.raises(ValueError, match="exactly when it is dismissed"):
        PurchaseList(
            LIST_ID,
            PurchaseListStatus.TO_BUY,
            PurchaseListOrigin.DESKTOP,
            NOW,
            "victor",
            dismissed_at=NOW,
            dismissed_by="ana",
            dismissal_reason="x",
        )
    assert marked.dismissed_at is None
