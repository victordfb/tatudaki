from typing import Never

from cava.core.collection.application.ports.collection_run_repository import CollectionRunRepository
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth, SourceHealthView
from cava.core.collection.domain.source import Source
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.shared_kernel.result import Ok, Result


class ListSourcesHealthHandler:
    def __init__(
        self, connectors: SourceConnectors, source_health: SourceHealthRepository, runs: CollectionRunRepository
    ) -> None:
        self._connectors = connectors
        self._source_health = source_health
        self._runs = runs

    def handle(self, request: ListSourcesHealth) -> Result[tuple[SourceHealthView, ...], Never]:
        health_by_source = {health.source_id: health for health in self._source_health.list_all()}
        return Ok(
            tuple(
                self._view_of(source, health_by_source.get(source.source_id)) for source in self._connectors.sources()
            )
        )

    def _view_of(self, source: Source, health: SourceHealth | None) -> SourceHealthView:
        if health is None:
            return _never_read(source)
        last_run = self._runs.get(health.last_run_id)
        return SourceHealthView(
            source=source.source_id.value,
            name=source.name,
            health=health.health.value,
            reason=None if health.reason is None else health.reason.value,
            detail=None if last_run is None or last_run.failure is None else last_run.failure.detail,
            offers_are_stale=health.offers_are_stale,
            since=health.since,
            checked_at=health.checked_at,
            last_run_results=health.last_run_results,
            last_healthy_at=health.last_healthy_at,
            last_healthy_results=health.last_healthy_results,
        )


def _never_read(source: Source) -> SourceHealthView:
    return SourceHealthView(
        source=source.source_id.value,
        name=source.name,
        health=None,
        reason=None,
        detail=None,
        offers_are_stale=False,
        since=None,
        checked_at=None,
        last_run_results=None,
        last_healthy_at=None,
        last_healthy_results=None,
    )
