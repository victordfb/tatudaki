from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import UUID

from cava.core.planning.application.commands.replan_remaining import ReplanRemaining
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_purchase import PlanSuperseded, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import (
    GetPurchaseStatus,
    PurchaseListNotMarked,
    PurchaseStatusView,
)
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.formatting import parse_amount, parse_optional_amount
from cava.desktop.messages import UNEXPECTED_ERROR, describe_error, describe_warning
from cava.desktop.plan_screen_model import PlanScreenModel, build_plan_screen_model

BLANK_REASON = "Informe o motivo."


@dataclass(frozen=True, slots=True)
class _Snapshot:
    plan: BuyPlanView
    status: PurchaseStatusView | None
    plans: tuple[BuyPlanSummary, ...]


@dataclass(frozen=True, slots=True)
class _Loaded:
    snapshot: _Snapshot
    message: str | None = None
    notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Failed:
    message: str
    reopen: UUID | None = None  # the screen was out of date: show this plan instead


class PlanViewModel:
    """Screen 2: one plan, its purchases and what can be done with it. Every request runs off the UI thread."""

    def __init__(self, mediator: Mediator, dispatcher: Dispatcher, operator: str) -> None:
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._operator = operator
        self._snapshot: _Snapshot | None = None
        self.model: PlanScreenModel | None = None
        self.message: str | None = None
        self.notices: tuple[str, ...] = ()
        self.busy = False
        self._listeners: list[Callable[[], None]] = []
        self._then: Callable[[], None] | None = None
        self._pending_show: tuple[BuyPlanView, Callable[[], None] | None] | None = None

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def show(self, plan: BuyPlanView, then: Callable[[], None] | None = None) -> None:
        """Shows a plan that was just fetched, then calls `then`; a plan asked for while busy waits its turn.

        A second pending show overwrites the first: the latest plan wins and the earlier `then` is dropped.
        """
        if self.busy:
            self._pending_show = (plan, then)
            return
        self._start(lambda: _Loaded(self._load(plan)), then)

    def open(self, plan_id: UUID) -> None:
        self._start(lambda: _Loaded(self._load(call(self._mediator, GetPlan(plan_id)))))

    def refresh(self) -> None:
        if self._snapshot is not None:
            self.open(self._snapshot.plan.buy_plan_id)

    def load_history(self) -> None:
        snapshot = self._snapshot
        if snapshot is not None:
            self._start(lambda: _Loaded(replace(snapshot, plans=call(self._mediator, ListPlans()))))

    def mark_bought(self, order_number: int, amount: str, shipping_paid: str = "", tracking: str = "") -> str | None:
        """Sends the record; returns the reason why the dialog must stay open, or None when it was sent."""
        match parse_amount(amount):
            case Err(message):
                return message
            case Ok(amount_paid):
                pass
        match parse_optional_amount(shipping_paid):
            case Err(message):
                return message
            case Ok(shipping):
                pass
        snapshot = self._snapshot
        if snapshot is None:
            return UNEXPECTED_ERROR
        self._start(lambda: self._record(snapshot, order_number, amount_paid, shipping, tracking.strip() or None))
        return None

    def replan_remaining(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        list_id = snapshot.plan.shopping_list_id

        def work() -> _Loaded:
            replanned = call(self._mediator, ReplanRemaining(list_id, include_stale=False))
            return _Loaded(self._load(call(self._mediator, GetPlan(replanned.buy_plan_id))))

        self._start(work)

    def dismiss(self, reason: str) -> str | None:
        """Gives the list up for good; returns why it was not sent, or None when it was."""
        snapshot = self._snapshot
        if snapshot is None:
            return UNEXPECTED_ERROR
        if not reason.strip():
            return BLANK_REASON
        list_id = snapshot.plan.shopping_list_id

        def work() -> _Loaded:
            call(self._mediator, DismissPurchaseList(list_id, reason.strip(), self._operator))
            return _Loaded(replace(snapshot, status=self._status_of(list_id)))

        self._start(work)
        return None

    def _record(
        self, snapshot: _Snapshot, order_number: int, amount: Money, shipping: Money | None, tracking: str | None
    ) -> _Loaded:
        list_id = snapshot.plan.shopping_list_id
        call(self._mediator, MarkListToBuy(list_id, self._operator))
        request = RecordPurchase(
            snapshot.plan.buy_plan_id,
            order_number,
            amount,
            self._operator,
            tracking=tracking,
            shipping_paid=shipping,
        )
        recorded = call(self._mediator, request)
        notices = tuple(describe_warning(warning) for warning in recorded.warnings)
        return _Loaded(replace(snapshot, status=self._status_of(list_id)), notices=notices)

    def _load(self, plan: BuyPlanView) -> _Snapshot:
        status = self._status_of(plan.shopping_list_id)
        return _Snapshot(plan, status, call(self._mediator, ListPlans()))

    def _status_of(self, list_id: UUID) -> PurchaseStatusView | None:
        """A list that was never marked has no status; that is not an error."""
        match self._mediator.send(GetPurchaseStatus(list_id)):
            case Ok(status):
                return status
            case Err(PurchaseListNotMarked()):
                return None
            case Err(error):
                raise CallFailed(describe_error(error), error)

    def _start(self, work: Callable[[], _Loaded], then: Callable[[], None] | None = None) -> None:
        if self.busy:
            return
        self.busy = True
        self._then = then
        self._notify()
        self._dispatcher.run_in_background(lambda: self._guarded(work), self._finish)

    def _guarded(self, work: Callable[[], _Loaded]) -> _Loaded | _Failed:
        try:
            return work()
        except CallFailed as failed:
            reopen = failed.error.latest_plan_id if isinstance(failed.error, PlanSuperseded) else None
            return _Failed(failed.message, reopen)
        except Exception:
            log_unexpected("working on a buy plan")
            return _Failed(UNEXPECTED_ERROR)

    def _finish(self, outcome: _Loaded | _Failed) -> None:
        self.busy = False
        then, self._then = self._then, None
        match outcome:
            case _Loaded(snapshot, message, notices):
                self._apply(snapshot, message, notices)
            case _Failed(message, reopen):
                self.message = message
                self.notices = ()
                self._notify()
                if reopen is not None:
                    self._start(lambda: self._reopened(reopen, message))
        if then is not None:
            then()
        pending, self._pending_show = self._pending_show, None
        if pending is not None:
            self.show(*pending)

    def _reopened(self, plan_id: UUID, message: str) -> _Loaded:
        return _Loaded(self._load(call(self._mediator, GetPlan(plan_id))), message)

    def _apply(self, snapshot: _Snapshot, message: str | None, notices: tuple[str, ...]) -> None:
        self._snapshot = snapshot
        self.model = build_plan_screen_model(snapshot.plan, snapshot.status, snapshot.plans)
        self.message = message
        self.notices = notices
        self._notify()

    def _notify(self) -> None:
        for listener in self._listeners:
            listener()
