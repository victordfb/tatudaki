from datetime import datetime, timedelta

from cava.core.collection.application.handlers.list_sources_health_handler import ListSourcesHealthHandler
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth, SourceHealthView
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemorySourceConnectors,
    InMemorySourceHealthRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Ok

TERABYTE = Source(SourceId("terabyte"), "Terabyte")
MERCADO_LIVRE = Source(SourceId("mercado-livre"), "Mercado Livre")
KABUM = Source(SourceId("kabum"), "Kabum")
MONDAY = datetime(2026, 12, 21, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
TUESDAY, WEDNESDAY = MONDAY + timedelta(days=1), MONDAY + timedelta(days=2)
HUMAN_CHECK = ConnectorFailure(FailureKind.HUMAN_CHECK, "https://shop.example/1 asked for a human check")
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")


class Sources:
    def __init__(self, *sources: Source) -> None:
        self.connectors = InMemorySourceConnectors({source: FakeSourceConnector() for source in sources})
        self.runs = InMemoryCollectionRunRepository()
        self.health = InMemorySourceHealthRepository()

    def ran(self, source: Source, at: datetime, results: int, *failures: ConnectorFailure) -> None:
        """One finished run with one good read when it has results, and these failed reads."""
        run = CollectionRun.start(source.source_id, at)
        self.runs.add(run)
        run = run.read_succeeded() if results or not failures else run
        for failure in failures:
            run = run.read_failed(failure)
        run = run.finish(at)
        health = SourceHealth.after(run, results, self.health.get(source.source_id))
        assert health is not None
        self.health.save(health)
        self.runs.save(run)

    def listed(self) -> tuple[SourceHealthView, ...]:
        result = ListSourcesHealthHandler(self.connectors, self.health, self.runs).handle(ListSourcesHealth())
        assert isinstance(result, Ok)
        return result.value


def never_read(source: str, name: str) -> SourceHealthView:
    return SourceHealthView(
        source=source,
        name=name,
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


def test_every_registered_source_is_listed_in_registration_order_without_opening_one() -> None:
    sources = Sources(TERABYTE, MERCADO_LIVRE, KABUM)
    sources.ran(KABUM, MONDAY, 1)

    assert [view.source for view in sources.listed()] == ["terabyte", "mercado-livre", "kabum"]
    assert sources.connectors.opened == []


def test_a_source_never_read_has_no_health() -> None:
    assert Sources(MERCADO_LIVRE).listed() == (never_read("mercado-livre", "Mercado Livre"),)


def test_without_registered_sources_nothing_is_listed() -> None:
    assert Sources().listed() == ()


def test_a_stored_source_that_is_no_longer_registered_is_not_listed() -> None:
    sources = Sources(KABUM)
    sources.ran(TERABYTE, MONDAY, 1)

    assert sources.listed() == (never_read("kabum", "Kabum"),)


def test_a_blocked_source_shows_why_since_when_and_its_last_healthy_run() -> None:
    sources = Sources(MERCADO_LIVRE)
    sources.ran(MERCADO_LIVRE, MONDAY, 48)
    sources.ran(MERCADO_LIVRE, TUESDAY, 2, HUMAN_CHECK)
    sources.ran(MERCADO_LIVRE, WEDNESDAY, 0, HUMAN_CHECK)

    assert sources.listed() == (
        SourceHealthView(
            source="mercado-livre",
            name="Mercado Livre",
            health="blocked",
            reason="human_check",
            detail="https://shop.example/1 asked for a human check",
            offers_are_stale=False,
            since=TUESDAY,
            checked_at=WEDNESDAY,
            last_run_results=0,
            last_healthy_at=MONDAY,
            last_healthy_results=48,
        ),
    )


def test_a_failing_source_shows_its_reason_and_that_its_offers_are_stale() -> None:
    sources = Sources(KABUM, TERABYTE)
    sources.ran(KABUM, MONDAY, 0, TIMEOUT)
    sources.ran(TERABYTE, MONDAY, 5)
    sources.ran(TERABYTE, TUESDAY, 0)

    kabum, terabyte = sources.listed()

    assert (kabum.health, kabum.reason, kabum.detail) == ("failing", "run_failed", "slow page")
    assert (kabum.last_healthy_at, kabum.last_healthy_results) == (None, None)
    assert (terabyte.health, terabyte.reason, terabyte.detail) == ("failing", "no_results", None)
    assert kabum.offers_are_stale
    assert terabyte.offers_are_stale


def test_a_healthy_source_shows_the_detail_of_a_run_that_failed_after_giving_results() -> None:
    sources = Sources(KABUM)
    sources.ran(KABUM, MONDAY, 1, TIMEOUT, TIMEOUT, TIMEOUT)

    [kabum] = sources.listed()

    assert (kabum.health, kabum.reason, kabum.detail) == ("healthy", None, "slow page")
