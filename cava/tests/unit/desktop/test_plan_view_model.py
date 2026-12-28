import logging
from datetime import datetime
from typing import Any
from uuid import uuid4

import pytest

from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.planning.application.commands.replan_remaining import (
    NothingRecorded,
    NothingRemaining,
    NotToBuy,
    RemainingReplanned,
    ReplanRemaining,
)
from cava.core.planning.application.queries.get_plan import GetPlan, PlanNotFound
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.purchasing.application.commands.dismiss_purchase_list import (
    AlreadyDismissed,
    DismissPurchaseList,
    PurchaseListDismissed,
)
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import (
    ListHasNoPlan,
    ListMarkedToBuy,
    MarkListToBuy,
    QuoteListCannotBeBought,
)
from cava.core.purchasing.application.commands.record_purchase import (
    ListNotMarkedToBuy,
    OrderAlreadyRecorded,
    OrderNotFound,
    PlacedInTheFuture,
    PlanSuperseded,
    PurchaseRecorded,
    RecordPurchase,
)
from cava.core.purchasing.application.commands.record_purchase import PlanNotFound as PlanNotFoundOnRecord
from cava.core.purchasing.application.queries.get_purchase_status import GetPurchaseStatus, PurchaseListNotMarked
from cava.core.shared_kernel.messaging import NoHandlerRegistered
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import UNEXPECTED_ERROR, describe_error
from cava.desktop.plan_view_model import BLANK_REASON, PlanViewModel
from tests.desktop_world import (
    CREATED,
    LIST_ID,
    NEWER_PLAN_ID,
    NOW,
    PLAN_ID,
    FakeMediator,
    Recorder,
    a_plan,
    a_recorded_order_status,
    a_status,
    a_summary,
    a_warning,
    an_unrecorded_order_status,
)

INVALID_AMOUNT = "Valor inválido. Use o formato R$ 1.234,56."


def marked() -> ListMarkedToBuy:
    return ListMarkedToBuy(LIST_ID, PLAN_ID, 1, NOW, "victor", False, "desktop")


def recorded(replayed: bool = False, warnings: tuple = ()) -> PurchaseRecorded:  # type: ignore[type-arg]
    zero = Money.zero()
    return PurchaseRecorded(
        purchase_id=uuid4(),
        shopping_list_id=LIST_ID,
        plan_id=PLAN_ID,
        order_number=1,
        planned_total=Money.of("4196.70"),
        amount_paid=Money.of("4230.00"),
        deviation_amount=Money.of("33.30"),
        deviation_percent=None,
        planned_shipping=zero,
        shipping_paid=None,
        shipping_deviation_amount=None,
        shipping_deviation_percent=None,
        tracking=None,
        placed_at=NOW,
        recorded_at=NOW,
        recorded_by="victor",
        frozen_at=NOW,
        coupon_codes=(),
        coupon_results=(),
        warnings=warnings,
        replayed=replayed,
    )


def a_mediator() -> FakeMediator:
    return (
        FakeMediator()
        .reply(GetPlan, a_plan())
        .reply(ListPlans, (a_summary(),))
        .reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)))
        .reply(MarkListToBuy, marked())
        .reply(RecordPurchase, recorded())
    )


def an_open_model(mediator: FakeMediator | None = None) -> tuple[PlanViewModel, FakeMediator]:
    used = a_mediator() if mediator is None else mediator
    model = PlanViewModel(used, ImmediateDispatcher(), "victor")
    model.show(a_plan())
    used.sent.clear()
    return model, used


def after_recording() -> tuple[PlanViewModel, FakeMediator]:
    mediator = a_mediator()
    model, _ = an_open_model(mediator)
    mediator.reply(
        GetPurchaseStatus,
        a_status((a_recorded_order_status(1), an_unrecorded_order_status(2, "8000.00"))),
    )
    return model, mediator


def test_showing_a_plan_builds_the_model_and_reads_status_and_history() -> None:
    mediator = a_mediator()
    model = PlanViewModel(mediator, ImmediateDispatcher(), "victor")
    model.show(a_plan())
    assert mediator.sent_types() == [GetPurchaseStatus, ListPlans]
    assert model.model is not None
    assert model.model.totals.pay_now == "R$ 18.432,10"
    assert [order.can_mark_bought for order in model.model.orders] == [True, True]
    assert len(model.model.history) == 1
    assert model.message is None
    assert model.busy is False


def test_nothing_is_shown_before_a_plan_is_opened() -> None:
    model = PlanViewModel(a_mediator(), ImmediateDispatcher(), "victor")
    assert model.model is None
    model.refresh()
    model.replan_remaining()
    model.load_history()
    assert model.model is None
    assert model.dismiss("motivo") == UNEXPECTED_ERROR
    assert model.mark_bought(1, "10,00") == UNEXPECTED_ERROR


def test_recording_marks_the_list_records_and_reads_the_status_in_order() -> None:
    model, mediator = after_recording()
    mediator.sent.clear()

    assert model.mark_bought(1, "4.230,00") is None

    assert mediator.sent_types() == [MarkListToBuy, RecordPurchase, GetPurchaseStatus]
    assert mediator.sent[0] == MarkListToBuy(LIST_ID, "victor")
    record = mediator.sent_of(RecordPurchase)[0]
    assert record.plan_id == PLAN_ID
    assert record.order_number == 1
    assert record.amount_paid == Money.of("4230.00")
    assert record.recorded_by == "victor"
    assert record.shipping_paid is None
    assert record.tracking is None
    assert record.placed_at is None


def test_after_recording_the_order_shows_what_was_paid_and_the_deviation() -> None:
    model, _ = after_recording()
    model.mark_bought(1, "4.230,00")
    assert model.model is not None
    first, second = model.model.orders
    assert first.purchase is not None
    assert first.purchase.paid == "Comprado: R$ 4.230,00 (previsto R$ 4.196,70)"
    assert first.purchase.deviation == "Desvio: +R$ 33,30 (+0,8%)"
    assert first.can_mark_bought is False
    assert second.can_mark_bought is True
    assert model.model.can_replan is True
    assert model.model.can_dismiss is True
    assert model.model.accuracy is not None


def test_shipping_and_tracking_are_passed_on_and_blank_tracking_is_none() -> None:
    model, mediator = after_recording()
    mediator.sent.clear()
    model.mark_bought(1, "R$ 4.230,00", "35,00", "  BR123  ")
    record = mediator.sent_of(RecordPurchase)[0]
    assert record.shipping_paid == Money.of("35.00")
    assert record.tracking == "BR123"
    model.mark_bought(2, "10,00", "", "   ")
    assert mediator.sent_of(RecordPurchase)[1].tracking is None


@pytest.mark.parametrize("amount", ["", "0", "-5", "abc", "4230.50", "4,5"])
def test_a_bad_amount_keeps_the_dialog_open_and_sends_nothing(amount: str) -> None:
    model, mediator = an_open_model()
    assert model.mark_bought(1, amount) == INVALID_AMOUNT
    assert mediator.sent == []


def test_a_bad_shipping_amount_keeps_the_dialog_open() -> None:
    model, mediator = an_open_model()
    assert model.mark_bought(1, "100,00", "xx") == INVALID_AMOUNT
    assert mediator.sent == []


@pytest.mark.parametrize(
    "error", [ListHasNoPlan(LIST_ID), QuoteListCannotBeBought(LIST_ID), ListDismissed(LIST_ID), ListNotFound(LIST_ID)]
)
def test_when_marking_fails_nothing_is_recorded(error: object) -> None:
    model, mediator = an_open_model()
    mediator.reply(MarkListToBuy, Err(error))
    model.mark_bought(1, "4.230,00")
    assert mediator.sent_types() == [MarkListToBuy]
    assert model.message == describe_error(error)
    assert model.message not in (None, "")
    assert model.model is not None
    assert model.model.orders[0].purchase is None


_RECORD_ERRORS = [
    PlanNotFoundOnRecord(PLAN_ID),
    OrderNotFound(PLAN_ID, 1),
    OrderAlreadyRecorded(uuid4()),
    PlacedInTheFuture(datetime(2030, 1, 1, tzinfo=CREATED.tzinfo)),
    InvalidPurchaseRequest("x"),
    ListDismissed(LIST_ID),
    ListNotMarkedToBuy(LIST_ID),
]


@pytest.mark.parametrize("error", _RECORD_ERRORS, ids=lambda error: type(error).__name__)
def test_record_errors_show_their_pt_br_message_and_keep_the_screen(error: object) -> None:
    model, mediator = an_open_model()
    mediator.reply(RecordPurchase, Err(error))
    model.mark_bought(1, "4.230,00")
    assert model.message == describe_error(error)
    assert model.message != UNEXPECTED_ERROR
    assert model.model is not None
    assert model.model.plan_id == PLAN_ID
    assert GetPlan not in mediator.sent_types()
    assert model.busy is False


def test_a_superseded_plan_reopens_the_latest_one_keeping_the_message() -> None:
    model, mediator = an_open_model()
    error = PlanSuperseded(PLAN_ID, NEWER_PLAN_ID)
    mediator.reply(RecordPurchase, Err(error))
    mediator.reply(GetPlan, a_plan(plan_id=NEWER_PLAN_ID, name="Upgrade v2"))
    model.mark_bought(1, "4.230,00")
    assert mediator.sent_of(GetPlan)[0].buy_plan_id == NEWER_PLAN_ID
    assert model.model is not None
    assert model.model.plan_id == NEWER_PLAN_ID
    assert model.model.title == "Upgrade v2"
    assert model.message == describe_error(error)


def test_warnings_are_shown_as_notices_and_are_not_errors() -> None:
    model, mediator = after_recording()
    mediator.reply(RecordPurchase, recorded(warnings=(a_warning(),)))
    model.mark_bought(1, "4.230,00")
    assert model.notices == ("Atenção: limite por CPF já usado em 20/12/2026 (2 de 2 unidades)",)
    assert model.message is None


def test_a_replayed_record_looks_like_any_other() -> None:
    model, mediator = after_recording()
    mediator.reply(RecordPurchase, recorded(replayed=True))
    model.mark_bought(1, "4.230,00")
    assert model.message is None
    assert model.model is not None
    assert model.model.orders[0].purchase is not None


def test_notices_are_cleared_by_the_next_action() -> None:
    model, mediator = after_recording()
    mediator.reply(RecordPurchase, recorded(warnings=(a_warning(),)))
    model.mark_bought(1, "4.230,00")
    model.refresh()
    assert model.notices == ()


def test_an_unexpected_exception_is_logged_and_shown_generically(caplog: pytest.LogCaptureFixture) -> None:
    model, mediator = an_open_model()
    mediator.reply(RecordPurchase, RuntimeError("boom"))
    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        model.mark_bought(1, "4.230,00")
    assert model.message == UNEXPECTED_ERROR
    assert any(record.exc_info for record in caplog.records)
    assert model.busy is False


def test_a_missing_handler_is_an_unexpected_error() -> None:
    model, mediator = an_open_model()
    mediator.reply(MarkListToBuy, Err(NoHandlerRegistered(MarkListToBuy)))
    model.mark_bought(1, "4.230,00")
    assert model.message == UNEXPECTED_ERROR


def test_a_status_failure_other_than_not_marked_is_an_error() -> None:
    mediator = a_mediator().reply(GetPurchaseStatus, RuntimeError("db down"))
    model = PlanViewModel(mediator, ImmediateDispatcher(), "victor")
    model.show(a_plan())
    assert model.message == UNEXPECTED_ERROR
    assert model.model is None


def test_replanning_the_remaining_loads_the_new_plan() -> None:
    model, mediator = after_recording()
    mediator.sent.clear()
    new_plan_id = uuid4()
    replanned = RemainingReplanned(
        new_plan_id, LIST_ID, 1, 1, Money.zero(), Money.zero(), Money.zero(), None, True, True
    )
    mediator.reply(ReplanRemaining, replanned)
    mediator.reply(GetPlan, a_plan(plan_id=new_plan_id, name="Upgrade v3"))
    model.replan_remaining()
    assert mediator.sent[0] == ReplanRemaining(LIST_ID, include_stale=False)
    assert mediator.sent_of(GetPlan)[0].buy_plan_id == new_plan_id
    assert model.model is not None
    assert model.model.title == "Upgrade v3"
    assert model.message is None


@pytest.mark.parametrize(
    "error",
    [
        NothingRecorded(LIST_ID),
        NothingRemaining(LIST_ID),
        NotToBuy(LIST_ID, False),
        MissingShippingFees(("Kabum",)),
        PlanningFailed("x"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_replan_errors_have_pt_br_messages(error: object) -> None:
    model, mediator = after_recording()
    mediator.reply(ReplanRemaining, Err(error))
    model.replan_remaining()
    assert model.message == describe_error(error)
    assert model.model is not None
    assert model.model.plan_id == PLAN_ID


def test_dismissing_needs_a_reason() -> None:
    model, mediator = after_recording()
    mediator.sent.clear()
    assert model.dismiss("   ") == BLANK_REASON
    assert model.dismiss("") == BLANK_REASON
    assert mediator.sent == []


def test_dismissing_sends_the_trimmed_reason_and_shows_the_list_dismissed() -> None:
    model, mediator = after_recording()
    mediator.sent.clear()
    mediator.reply(
        DismissPurchaseList,
        PurchaseListDismissed(LIST_ID, "desisti", "victor", NOW),
    )
    mediator.reply(
        GetPurchaseStatus,
        a_status((a_recorded_order_status(1),), status="dismissed", dismissal_reason="desisti"),
    )
    assert model.dismiss("  desisti  ") is None
    assert mediator.sent[0] == DismissPurchaseList(LIST_ID, "desisti", "victor")
    assert model.model is not None
    assert model.model.read_only is True
    assert model.model.read_only_note == "Lista dispensada: desisti"
    assert model.model.can_replan is False
    assert model.model.can_dismiss is False
    assert all(order.can_mark_bought is False for order in model.model.orders)


def test_dismiss_errors_are_translated() -> None:
    model, mediator = after_recording()
    mediator.reply(DismissPurchaseList, Err(AlreadyDismissed(LIST_ID)))
    model.dismiss("x")
    assert model.message == describe_error(AlreadyDismissed(LIST_ID))


def test_opening_an_earlier_plan_sends_get_plan() -> None:
    model, mediator = an_open_model()
    older = uuid4()
    mediator.reply(GetPlan, a_plan(plan_id=older, name="Antigo"))
    model.open(older)
    assert mediator.sent_of(GetPlan)[0].buy_plan_id == older
    assert model.model is not None
    assert model.model.title == "Antigo"


def test_an_earlier_plan_of_a_marked_list_is_read_only() -> None:
    mediator = a_mediator()
    model, _ = an_open_model(mediator)
    older = uuid4()
    mediator.reply(GetPlan, a_plan(plan_id=older))
    mediator.reply(GetPurchaseStatus, a_status((a_recorded_order_status(1),), plan_id=PLAN_ID))
    model.open(older)
    assert model.model is not None
    assert model.model.read_only_note == "Há um plano mais novo para esta lista."
    assert all(order.can_mark_bought is False for order in model.model.orders)


def test_opening_a_missing_plan_shows_a_message_and_keeps_the_screen() -> None:
    model, mediator = an_open_model()
    mediator.reply(GetPlan, Err(PlanNotFound(uuid4())))
    model.open(uuid4())
    assert model.message == "O plano não foi encontrado."
    assert model.model is not None
    assert model.model.plan_id == PLAN_ID


def test_loading_the_history_sends_list_plans_only() -> None:
    model, mediator = an_open_model()
    mediator.reply(ListPlans, (a_summary(PLAN_ID), a_summary(NEWER_PLAN_ID, name="Outra")))
    model.load_history()
    assert mediator.sent_types() == [ListPlans]
    assert model.model is not None
    assert [row.plan_id for row in model.model.history] == [PLAN_ID, NEWER_PLAN_ID]


def test_refresh_reopens_the_current_plan() -> None:
    model, mediator = an_open_model()
    model.refresh()
    assert mediator.sent_of(GetPlan)[0].buy_plan_id == PLAN_ID


class DeferredDispatcher:
    """Keeps the work until the test runs it, so the view model stays busy in between."""

    def __init__(self) -> None:
        self.pending: list[tuple[Any, Any]] = []

    def run_in_background(self, work: Any, on_done: Any) -> None:
        self.pending.append((work, on_done))

    def run_next(self) -> None:
        work, on_done = self.pending.pop(0)
        on_done(work())


def test_a_show_while_busy_is_not_dropped_it_runs_after_the_first_one_finishes() -> None:
    mediator = a_mediator()
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(mediator, dispatcher, "victor")
    model.show(a_plan())
    assert model.busy is True
    model.show(a_plan(plan_id=NEWER_PLAN_ID))
    assert len(dispatcher.pending) == 1

    dispatcher.run_next()

    assert len(dispatcher.pending) == 1
    assert model.busy is True
    assert model.model is not None
    assert model.model.plan_id == PLAN_ID
    dispatcher.run_next()
    assert model.busy is False
    assert dispatcher.pending == []
    assert model.model.plan_id == NEWER_PLAN_ID


def test_other_actions_while_busy_are_still_ignored() -> None:
    mediator = a_mediator()
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(mediator, dispatcher, "victor")
    model.show(a_plan())
    dispatcher.run_next()
    mediator.sent.clear()
    model.refresh()
    assert model.busy is True
    model.refresh()
    model.open(uuid4())
    model.load_history()
    model.replan_remaining()
    assert len(dispatcher.pending) == 1
    dispatcher.run_next()
    assert model.busy is False
    assert dispatcher.pending == []
    assert mediator.sent_of(ReplanRemaining) == []
    assert len(mediator.sent_of(GetPlan)) == 1


def test_a_second_show_while_busy_keeps_only_the_last_one_asked_for() -> None:
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(a_mediator(), dispatcher, "victor")
    model.show(a_plan())
    model.show(a_plan(plan_id=uuid4()))
    model.show(a_plan(plan_id=NEWER_PLAN_ID))
    dispatcher.run_next()
    dispatcher.run_next()
    assert dispatcher.pending == []
    assert model.model is not None
    assert model.model.plan_id == NEWER_PLAN_ID


def test_then_runs_after_the_load_finished_and_the_model_was_updated() -> None:
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(a_mediator(), dispatcher, "victor")
    seen: list[tuple[bool, object]] = []
    model.show(a_plan(), lambda: seen.append((model.busy, model.model)))
    assert seen == []

    dispatcher.run_next()

    assert len(seen) == 1
    busy, shown = seen[0]
    assert busy is False
    assert shown is model.model
    assert model.model is not None
    assert model.model.plan_id == PLAN_ID


def test_then_runs_also_when_the_load_fails_and_the_model_stays_empty() -> None:
    mediator = a_mediator().reply(ListPlans, Err(NoHandlerRegistered(ListPlans)))
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(mediator, dispatcher, "victor")
    seen: list[tuple[bool, str | None]] = []
    model.show(a_plan(), lambda: seen.append((model.busy, model.message)))

    dispatcher.run_next()

    assert len(seen) == 1
    assert seen[0][0] is False
    assert seen[0][1] is not None
    assert model.model is None


def test_then_runs_when_the_load_raises_an_unexpected_error() -> None:
    mediator = a_mediator().reply(ListPlans, RuntimeError("boom"))
    model = PlanViewModel(mediator, ImmediateDispatcher(), "victor")
    seen: list[str | None] = []
    model.show(a_plan(), lambda: seen.append(model.message))
    assert seen == [UNEXPECTED_ERROR]


def test_a_pending_show_runs_with_its_own_then_and_the_first_then_runs_once() -> None:
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(a_mediator(), dispatcher, "victor")
    order: list[str] = []
    model.show(a_plan(), lambda: order.append("first"))
    model.show(a_plan(plan_id=NEWER_PLAN_ID), lambda: order.append("second"))

    dispatcher.run_next()
    assert order == ["first"]
    dispatcher.run_next()
    assert order == ["first", "second"]
    assert dispatcher.pending == []


def test_a_pending_show_still_runs_when_the_first_load_failed() -> None:
    mediator = a_mediator().reply(ListPlans, Err(NoHandlerRegistered(ListPlans)), (a_summary(),))
    dispatcher = DeferredDispatcher()
    model = PlanViewModel(mediator, dispatcher, "victor")
    order: list[str] = []
    model.show(a_plan(), lambda: order.append("first"))
    model.show(a_plan(plan_id=NEWER_PLAN_ID), lambda: order.append("second"))

    dispatcher.run_next()
    dispatcher.run_next()

    assert order == ["first", "second"]
    assert model.model is not None
    assert model.model.plan_id == NEWER_PLAN_ID
    assert model.busy is False


def test_show_without_then_still_works_and_a_then_is_not_reused_by_a_later_load() -> None:
    model = PlanViewModel(a_mediator(), ImmediateDispatcher(), "victor")
    calls: list[int] = []
    model.show(a_plan(), lambda: calls.append(1))
    model.refresh()
    model.show(a_plan())
    assert calls == [1]


def test_listeners_are_told_when_busy_starts_and_when_the_result_arrives() -> None:
    mediator = a_mediator()
    recorder = Recorder()
    model = PlanViewModel(mediator, ImmediateDispatcher(), "victor")
    model.add_listener(recorder)
    model.show(a_plan())
    assert len(recorder.calls) == 2


def test_no_request_other_than_those_of_the_plan_screen_is_sent() -> None:
    model, mediator = after_recording()
    mediator.reply(
        ReplanRemaining,
        RemainingReplanned(NEWER_PLAN_ID, LIST_ID, 1, 1, Money.zero(), Money.zero(), Money.zero(), None, True, True),
    )
    mediator.reply(DismissPurchaseList, PurchaseListDismissed(LIST_ID, "x", "victor", NOW))
    model.mark_bought(1, "10,00")
    model.replan_remaining()
    model.dismiss("x")
    allowed = {
        MarkListToBuy,
        RecordPurchase,
        GetPurchaseStatus,
        GetPlan,
        ListPlans,
        ReplanRemaining,
        DismissPurchaseList,
    }
    assert set(mediator.sent_types()) <= allowed
