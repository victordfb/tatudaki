"""Fakes for the monitoring ports, shared by the handler, scheduler and composition tests."""

import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid7

from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.application.ports.run_stages import CollectionRejected
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.monitoring_run import ListResult, SourceResult, SourceStatus
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok, Result

SOURCE_NAMES = ("Kabum", "Pichau", "Terabyte", "Mercado Livre")


def sao_paulo(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """An instant of December 2026, the month the tests live in."""
    return datetime(2026, 12, day, hour, minute, second, tzinfo=BUSINESS_TIME_ZONE)


def completed_source(source: str = "Kabum", snapshots: int = 2) -> SourceResult:
    return SourceResult(source, SourceStatus.COMPLETED, snapshots=snapshots, health="healthy")


def failed_source(source: str = "Terabyte", kind: str = "timeout") -> SourceResult:
    return SourceResult(source, SourceStatus.FAILED, failure_kind=kind, failure_detail="slow", health="failing")


def every_source(*, failing: Iterable[str] = ()) -> tuple[SourceResult, ...]:
    failing = tuple(failing)
    return tuple(failed_source(name) if name in failing else completed_source(name) for name in SOURCE_NAMES)


class CallLog:
    """The order of the calls of every fake stage, and how many were inside a stage at the same time."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._lock = threading.Lock()
        self._inside = 0
        self.most_at_once = 0

    def enter(self, call: str) -> None:
        with self._lock:
            self.calls.append(call)
            self._inside += 1
            self.most_at_once = max(self.most_at_once, self._inside)

    def leave(self) -> None:
        with self._lock:
            self._inside -= 1


class FakeScope:
    def __init__(
        self,
        watched: tuple[UUID, ...] = (),
        saved: tuple[SavedList, ...] = (),
        purchase: tuple[UUID, ...] = (),
    ) -> None:
        self.watched, self.saved, self.purchase = watched, saved, purchase

    def watched_product_ids(self) -> tuple[UUID, ...]:
        return self.watched

    def saved_lists(self) -> tuple[SavedList, ...]:
        return self.saved

    def open_purchase_list_product_ids(self) -> tuple[UUID, ...]:
        return self.purchase


class TextsByProduct:
    """One text per product: `text-of-<n>` unless it was given, in the order the products come."""

    def __init__(self, texts: dict[UUID, str] | None = None) -> None:
        self.texts = texts or {}
        self.requested: list[tuple[UUID, ...]] = []

    def texts_for(self, product_ids: Iterable[UUID]) -> tuple[str, ...]:
        ids = tuple(product_ids)
        self.requested.append(ids)
        return tuple(self.texts.get(product_id, f"text-of-{product_id}") for product_id in ids)


class FakeCollection:
    def __init__(
        self,
        log: CallLog,
        answer: Result[tuple[SourceResult, ...], CollectionRejected] | Exception | None = None,
    ) -> None:
        self.log = log
        self.answer: Result[tuple[SourceResult, ...], CollectionRejected] | Exception = answer or Ok(every_source())
        self.searched: list[tuple[str, ...]] = []
        self.while_collecting: Callable[[], object] | None = None

    def collect(self, searches: tuple[str, ...]) -> Result[tuple[SourceResult, ...], CollectionRejected]:
        self.log.enter("collect")
        try:
            self.searched.append(searches)
            if self.while_collecting is not None:
                self.while_collecting()
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer
        finally:
            self.log.leave()


class FakeIdentification:
    def __init__(self, log: CallLog, error: Exception | None = None) -> None:
        self.log, self.error = log, error
        self.runs = 0

    def identify_all(self) -> None:
        self.log.enter("identify")
        try:
            self.runs += 1
            if self.error is not None:
                raise self.error
        finally:
            self.log.leave()


class FakeReplanner:
    def __init__(self, log: CallLog, answers: dict[UUID, ListResult | Exception] | None = None) -> None:
        self.log = log
        self.answers = answers or {}
        self.replanned: list[SavedList] = []

    def replan(self, saved_list: SavedList) -> ListResult:
        self.log.enter(f"replan {saved_list.name}")
        try:
            self.replanned.append(saved_list)
            answer = self.answers.get(saved_list.shopping_list_id)
            if isinstance(answer, Exception):
                raise answer
            return answer or ListResult.replanned(
                saved_list.shopping_list_id, saved_list.name, uuid7(), Money.of("10.00"), is_complete=True
            )
        finally:
            self.log.leave()


@dataclass
class RecordingListener:
    told: list[MonitoringRunView] = field(default_factory=list)
    error: Exception | None = None

    def run_finished(self, run: MonitoringRunView) -> None:
        self.told.append(run)
        if self.error is not None:
            raise self.error


def a_saved_list(name: str, *product_ids: UUID, shopping_list_id: UUID | None = None) -> SavedList:
    return SavedList(shopping_list_id or uuid7(), name, product_ids)
