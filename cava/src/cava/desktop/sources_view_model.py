from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth, SourceHealthView
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.browser_launcher import BrowserLauncher
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import (
    BROWSER_OPENED,
    BROWSER_UNAVAILABLE,
    RUN_BLOCKED,
    RUN_BLOCKED_AGAIN,
    RUN_DONE,
    RUN_FAILED,
    RUN_IDENTIFY_FAILED,
    RUN_IN_PROGRESS,
    RUN_NO_SOURCE_RESULT,
    RUN_NOTHING_TO_READ,
    RUN_REFUSED_BROWSER_OPEN,
    RUN_REFUSED_MONITORING,
    UNEXPECTED_ERROR,
    describe_error,
    failure_kind_name,
    health_name,
)
from cava.desktop.observable import Observable
from cava.desktop.sources_model import SourceRowModel, build_source_rows, prices_read

type SourcesState = Literal["idle", "loading", "ready", "error"]


@dataclass(frozen=True, slots=True)
class _Read:
    views: tuple[SourceHealthView, ...] | None
    error: str | None


@dataclass(frozen=True, slots=True)
class _RunDone:
    source_id: str
    text: str
    views: tuple[SourceHealthView, ...] | None


class SourcesViewModel(Observable):
    """Screen 6, first tab: each source's health, "Executar agora" and "Abrir navegador"."""

    def __init__(self, mediator: Mediator, dispatcher: Dispatcher, launcher: BrowserLauncher | None = None) -> None:
        super().__init__()
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._launcher = launcher
        self._generation = 0
        self._messages: dict[str, str] = {}
        self.rows: tuple[SourceRowModel, ...] = ()
        self.state: SourcesState = "idle"
        self.message: str | None = None
        self.busy_source: str | None = None

    @property
    def can_open_browser(self) -> bool:
        return self._launcher is not None

    def can_run(self, source_id: str) -> bool:
        """Global on purpose: one run at a time, so `source_id` does not change the answer."""
        return self.busy_source is None

    def can_open(self, source_id: str) -> bool:
        return self._launcher is not None and self.busy_source != source_id

    def row_message(self, source_id: str) -> str | None:
        if self.busy_source == source_id:
            return RUN_IN_PROGRESS
        return self._messages.get(source_id)

    def refresh(self) -> None:
        self._generation += 1
        generation = self._generation
        self.state = "loading"
        self._notify()
        self._dispatcher.run_in_background(self._read, lambda read: self._loaded(generation, read))

    def _read(self) -> _Read:
        try:
            return _Read(call(self._mediator, ListSourcesHealth()), None)
        except CallFailed as failed:
            return _Read(None, failed.message)
        except Exception:
            log_unexpected("reading the health of the sources")
            return _Read(None, UNEXPECTED_ERROR)

    def _loaded(self, generation: int, read: _Read) -> None:
        if generation != self._generation:
            return
        if read.views is None:
            self.state = "error"
            self.message = read.error
        else:
            self.rows = build_source_rows(read.views)
            self.state = "ready"
            self.message = None
        self._notify()

    def open_browser(self, source_id: str) -> None:
        launcher = self._launcher
        if launcher is None:
            self._messages[source_id] = BROWSER_UNAVAILABLE
            self._notify()
            return
        self._dispatcher.run_in_background(
            lambda: self._open(launcher, source_id), lambda text: self._opened(source_id, text)
        )

    def _open(self, launcher: BrowserLauncher, source_id: str) -> str:
        try:
            match launcher.open(source_id):
                case Ok():
                    return BROWSER_OPENED.format(name=self._name_of(source_id))
                case Err(error):
                    return describe_error(error)
        except Exception:
            log_unexpected("opening the browser")
            return UNEXPECTED_ERROR
        return UNEXPECTED_ERROR

    def _opened(self, source_id: str, text: str) -> None:
        self._messages[source_id] = text
        self._notify()

    def run_now(self, source_id: str) -> None:
        if self.busy_source is not None:
            return
        launcher = self._launcher
        if launcher is not None and launcher.is_open(source_id):
            self._messages[source_id] = RUN_REFUSED_BROWSER_OPEN
            self._notify()
            return
        was_blocked = any(row.source_id == source_id and row.is_blocked for row in self.rows)
        self.busy_source = source_id
        self._messages.pop(source_id, None)
        self._notify()
        self._dispatcher.run_in_background(lambda: self._run(source_id, was_blocked), self._ran)

    def _run(self, source_id: str, was_blocked: bool) -> _RunDone:
        try:
            runs = call(self._mediator, ListMonitoringRuns(limit=1))
            if runs and runs[0].status == "running":
                return _RunDone(source_id, RUN_REFUSED_MONITORING, None)
            texts = call(self._mediator, ListSearchTexts())
            collected = call(self._mediator, CollectOffers(searches=texts, sources=(source_id,)))
        except CallFailed as failed:
            return _RunDone(source_id, failed.message, None)
        except Exception:
            log_unexpected("running a source now")
            return _RunDone(source_id, UNEXPECTED_ERROR, None)
        identify_failed = not self._best_effort(lambda: call(self._mediator, IdentifyProduct()), "identifying listings")
        self._best_effort(lambda: call(self._mediator, ReconcileConnectorAlerts()), "reconciling connector alerts")
        views: tuple[SourceHealthView, ...] | None = None
        try:
            views = call(self._mediator, ListSourcesHealth())
        except CallFailed:
            views = None
        except Exception:
            log_unexpected("reading the health of the sources")
        outcome = next((run for run in collected.runs if run.source == source_id), None)
        health = self._health_after(source_id, outcome, views)
        text = self._outcome_text(outcome, health, was_blocked)
        if identify_failed:
            text = f"{text} — {RUN_IDENTIFY_FAILED}"
        return _RunDone(source_id, text, views)

    def _best_effort(self, action: Callable[[], object], what: str) -> bool:
        try:
            action()
        except CallFailed:
            return False
        except Exception:
            log_unexpected(what)
            return False
        return True

    @staticmethod
    def _health_after(
        source_id: str, outcome: SourceRunOutcome | None, views: tuple[SourceHealthView, ...] | None
    ) -> str | None:
        if views is not None:
            for view in views:
                if view.source == source_id:
                    return view.health
        return None if outcome is None else outcome.health

    @staticmethod
    def _outcome_text(outcome: SourceRunOutcome | None, health: str | None, was_blocked: bool) -> str:
        if outcome is None:
            return RUN_NO_SOURCE_RESULT
        if health == "blocked" or outcome.failure_kind == "human_check":
            return RUN_BLOCKED_AGAIN if was_blocked else RUN_BLOCKED
        if outcome.status == "failed":
            return RUN_FAILED.format(kind=failure_kind_name(outcome.failure_kind))
        if outcome.snapshots == 0 and outcome.failed_reads == 0:
            return RUN_NOTHING_TO_READ
        return RUN_DONE.format(prices=prices_read(outcome.snapshots), health=health_name(health))

    def _ran(self, done: _RunDone) -> None:
        self.busy_source = None
        self._messages[done.source_id] = done.text
        if done.views is not None:
            self.rows = build_source_rows(done.views)
            self.state = "ready"
        self._notify()

    def _name_of(self, source_id: str) -> str:
        return next((row.name for row in self.rows if row.source_id == source_id), source_id)
