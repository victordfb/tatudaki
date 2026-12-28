import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.queries.list_coupons import CouponView, ListCoupons
from cava.core.shared_kernel.messaging import Mediator, Request
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.coupons_model import CouponForm, CouponRowModel, build_coupon_rows
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import COUPON_ADDED, COUPON_MARKED_FAILED, COUPON_VERIFIED, UNEXPECTED_ERROR
from cava.desktop.observable import Observable

type CouponsState = Literal["idle", "loading", "ready", "error"]


@dataclass(frozen=True, slots=True)
class _Done:
    message: str | None
    error: str | None
    action_error: str | None
    coupons: tuple[CouponView, ...] | None
    sources: tuple[str, ...] | None


class CouponsViewModel(Observable):
    """Screen 6, second tab: the stored coupons, adding one by hand, and what happened at checkout."""

    def __init__(self, mediator: Mediator, dispatcher: Dispatcher, operator: str) -> None:
        super().__init__()
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._operator = operator
        self._generation = 0
        self._work_lock = threading.Lock()
        self.rows: tuple[CouponRowModel, ...] = ()
        self.sources: tuple[str, ...] = ()
        self.state: CouponsState = "idle"
        self.message: str | None = None
        self.error: str | None = None

    def refresh(self) -> None:
        self._run(None)

    def add(self, form: CouponForm) -> None:
        match form.to_command(self._operator):
            case Err(problem):
                self.error = problem
                self.message = None
                self._notify()
            case Ok(command):
                self._run(lambda: self._send(command, COUPON_ADDED))

    def verify(self, coupon_id: UUID) -> None:
        self._run(lambda: self._send(VerifyCoupon(coupon_id, self._operator), COUPON_VERIFIED))

    def mark_failed(self, coupon_id: UUID, note: str = "") -> None:
        command = MarkCouponFailed(coupon_id, self._operator, note.strip() or None)
        self._run(lambda: self._send(command, COUPON_MARKED_FAILED))

    def _send(self, request: Request[Any, Any], success: str) -> str:
        call(self._mediator, request)
        return success

    def _run(self, action: Callable[[], str] | None) -> None:
        self._generation += 1
        generation = self._generation
        self.state = "loading"
        self._notify()
        self._dispatcher.run_in_background(lambda: self._work(action), lambda done: self._finish(generation, done))

    def _work(self, action: Callable[[], str] | None) -> _Done:
        with self._work_lock:
            return self._work_locked(action)

    def _work_locked(self, action: Callable[[], str] | None) -> _Done:
        message: str | None = None
        error: str | None = None
        if action is not None:
            try:
                message = action()
            except CallFailed as failed:
                error = failed.message
            except Exception:
                log_unexpected("changing a coupon")
                error = UNEXPECTED_ERROR
        action_error = error
        coupons: tuple[CouponView, ...] | None = None
        sources: tuple[str, ...] | None = None
        try:
            coupons = call(self._mediator, ListCoupons())
            sources = tuple(view.name for view in call(self._mediator, ListSourcesHealth()))
        except CallFailed as failed:
            error = error or failed.message
        except Exception:
            log_unexpected("reading the coupons")
            error = error or UNEXPECTED_ERROR
        return _Done(message, error, action_error, coupons, sources)

    def _finish(self, generation: int, done: _Done) -> None:
        if generation == self._generation:
            if done.coupons is not None:
                self.rows = build_coupon_rows(done.coupons)
            if done.sources is not None:
                self.sources = done.sources
            self.message = done.message
            self.error = done.error
            self.state = "error" if done.error else "ready"
        else:
            if done.message is not None:
                self.message = done.message
                self.error = None
            if done.action_error is not None:
                self.error = done.action_error
                self.message = None
        self._notify()
