import logging
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from cava.core.monitoring.application.commands.execute_monitoring_run import (
    ExecuteMonitoringRun,
    UnknownMonitoringRun,
)
from cava.core.monitoring.application.handlers.monitoring_run_starter import notify
from cava.core.monitoring.application.handlers.run_views import to_run_view
from cava.core.monitoring.application.ports.monitored_scope import MonitoredScope, SavedList
from cava.core.monitoring.application.ports.monitoring_run_repository import MonitoringRunRepository
from cava.core.monitoring.application.ports.product_search_texts import ProductSearchTexts
from cava.core.monitoring.application.ports.run_gate import RunGate
from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.ports.run_stages import ListingIdentification, ListReplanner, OfferCollection
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.monitoring_run import (
    FAILURE_INVALID_REQUEST,
    FAILURE_UNEXPECTED,
    ListResult,
    MonitoringRunId,
    RunStatus,
    SourceResult,
    SourceStatus,
)
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Outcome:
    sources: tuple[SourceResult, ...] = ()
    lists: tuple[ListResult, ...] = ()
    failure_kind: str | None = None
    failure_detail: str | None = None


class ExecuteMonitoringRunHandler:
    """The pipeline of one run: collect, identify, re-optimize, one after the other (BR-MON-3, BR-MON-7)."""

    def __init__(
        self,
        runs: MonitoringRunRepository,
        gate: RunGate,
        scope: MonitoredScope,
        search_texts: ProductSearchTexts,
        collection: OfferCollection,
        identification: ListingIdentification,
        replanner: ListReplanner,
        listener: RunListener,
        clock: Clock,
    ) -> None:
        self._runs = runs
        self._gate = gate
        self._scope = scope
        self._search_texts = search_texts
        self._collection = collection
        self._identification = identification
        self._replanner = replanner
        self._listener = listener
        self._clock = clock

    def handle(self, request: ExecuteMonitoringRun) -> Result[MonitoringRunView, UnknownMonitoringRun]:
        run = self._runs.get(MonitoringRunId(request.run_id))
        if run is None:
            return Err(UnknownMonitoringRun(request.run_id))
        if run.status is not RunStatus.RUNNING:
            return Ok(to_run_view(run))  # not this call's run to work on, and the gate is not its to release
        try:
            outcome = self._pipeline()
            finished = run.finish(
                self._clock.now(), outcome.sources, outcome.lists, outcome.failure_kind, outcome.failure_detail
            )
            self._runs.save(finished)
        finally:
            self._gate.release()
        view = to_run_view(finished)
        notify(self._listener, view)
        return Ok(view)

    def _pipeline(self) -> _Outcome:
        collected = self._collect()
        if isinstance(collected, _Outcome):
            return collected
        saved_lists, sources = collected
        if not sources:
            return _Outcome()
        if not any(source.status is SourceStatus.COMPLETED for source in sources):
            return _Outcome(sources)  # nothing new was collected, so nothing is worth re-optimizing (D11)
        try:
            self._identification.identify_all()
        except Exception as error:
            _logger.exception("Identification failed in a monitoring run")
            return _Outcome(
                sources,
                tuple(ListResult.not_run(saved.shopping_list_id, saved.name) for saved in saved_lists),
                FAILURE_UNEXPECTED,
                f"{type(error).__name__} while identifying",
            )
        return _Outcome(sources, tuple(self._replan(saved) for saved in saved_lists))

    def _collect(self) -> _Outcome | tuple[tuple[SavedList, ...], tuple[SourceResult, ...]]:
        try:
            saved_lists = self._scope.saved_lists()
            product_ids = _distinct(
                (
                    *self._scope.watched_product_ids(),
                    *(product_id for saved in saved_lists for product_id in saved.product_ids),
                    *self._scope.open_purchase_list_product_ids(),
                )
            )
            if not product_ids and not saved_lists:
                return (), ()
            match self._collection.collect(_distinct_texts(self._search_texts.texts_for(product_ids))):
                case Err(rejected):
                    return _Outcome(failure_kind=FAILURE_INVALID_REQUEST, failure_detail=rejected.message)
                case Ok(sources):
                    return saved_lists, sources
        except Exception as error:
            _logger.exception("Collection failed in a monitoring run")
            return _Outcome(failure_kind=FAILURE_UNEXPECTED, failure_detail=f"{type(error).__name__} while collecting")

    def _replan(self, saved: SavedList) -> ListResult:
        try:
            return self._replanner.replan(saved)
        except Exception as error:
            _logger.exception("Re-optimizing the list %s failed in a monitoring run", saved.shopping_list_id)
            return ListResult.failed(
                saved.shopping_list_id, saved.name, FAILURE_UNEXPECTED, f"{type(error).__name__} while re-optimizing"
            )


def _distinct(product_ids: Iterable[UUID]) -> tuple[UUID, ...]:
    return tuple(dict.fromkeys(product_ids))


def _distinct_texts(texts: Iterable[str]) -> tuple[str, ...]:
    by_key: dict[str, str] = {}
    for text in texts:
        if text.strip():
            by_key.setdefault(text.strip().casefold(), text.strip())
    return tuple(by_key.values())
