"""Monitoring runs through the real mediator and SQLite with scripted sources and fake alert channels."""

from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.queries.list_alerts import AlertView, ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.ports.run_launcher import RunLauncher
from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.inline_run_launcher import DeferredRunLauncher, InlineRunLauncher
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.monitoring_world import sao_paulo

PICHAU = Source(SourceId("pichau"), "Pichau")
MERCADO_LIVRE = Source(SourceId("mercado-livre"), "Mercado Livre")
KABUM = Source(SourceId("kabum"), "Kabum")
SEARCH = "ryzen"


def a_listing(source: Source, number: int) -> ObservedListing:
    return ObservedListing(
        source_id=source.source_id,
        external_id=f"item-{number}",
        seller=Seller(source.source_id.value, source.name),
        url=f"https://{source.source_id.value}.example/item-{number}",
        title=f"Ryzen {number}",
        condition=Condition.NEW,
        card_price=Money.of("100.00"),
        pix_price=None,
        stock=None,
        seen_at=sao_paulo(27, 8),
    )


@dataclass
class AlertsStack:
    database_file: Path
    channel: FakeAlertChannel = field(default_factory=lambda: FakeAlertChannel("windows"))
    clock: FakeClock = field(default_factory=lambda: FakeClock(sao_paulo(28, 8)))
    fakes: dict[Source, FakeSourceConnector] = field(default_factory=dict)
    run_listener: RunListener | None = None
    deferred: bool = False
    launcher: DeferredRunLauncher | None = None
    engine: Engine = field(init=False)
    mediator: Mediator = field(init=False)
    listings: dict[Source, tuple[ObservedListing, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.engine = create_database_engine(self.database_file)
        upgrade_database(self.engine)
        product = Product(ProductId.new(), SEARCH)
        assert SqliteProductRepository(self.engine).add(product) == Ok(None)
        SqliteWatchedProductRepository(self.engine).watch(WatchedProduct(product.product_id.value, self.clock.now()))

    def start(self, *sources: Source, extra_channels: tuple[FakeAlertChannel, ...] = ()) -> None:
        for source in sources:
            self.fakes.setdefault(source, FakeSourceConnector())
        execute = lambda run_id: self.mediator.send(ExecuteMonitoringRun(run_id))  # noqa: E731
        run_launcher: RunLauncher
        if self.deferred:
            self.launcher = run_launcher = DeferredRunLauncher(execute)
        else:
            run_launcher = InlineRunLauncher(execute)
        self.mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=InMemoryOfferCatalog((), ()),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors(dict(self.fakes)),
            run_launcher=run_launcher,
            run_listener=self.run_listener,
            alert_channels=(self.channel, *extra_channels),
        )

    def restart(self, *sources: Source, extra_channels: tuple[FakeAlertChannel, ...] = ()) -> None:
        self.start(*sources, extra_channels=extra_channels)

    def gives_results(self, source: Source, count: int) -> None:
        found = tuple(a_listing(source, number) for number in range(count))
        self.listings[source] = found
        self.fakes[source].answer_search(SEARCH, Ok(found))

    def gives_nothing(self, source: Source) -> None:
        self.fakes[source].answer_search(SEARCH, Ok(()))
        for listing in self.listings.get(source, ()):
            self.fakes[source].answer_refresh(listing.key, Ok(ListingGone()))

    def asks_for_a_human(self, source: Source) -> None:
        self.fakes[source].answer_search(
            SEARCH, Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "the page asked for a human check"))
        )

    def run(self) -> MonitoringRunView:
        self.clock.advance(timedelta(hours=3))
        started = self.mediator.send(RunMonitoringNow())
        assert isinstance(started, Ok), started
        return started.value

    def last_run_status(self) -> str:
        runs = self.mediator.send(ListMonitoringRuns())
        assert isinstance(runs, Ok)
        return runs.value[0].status

    def alerts(self, *, unseen_only: bool = False) -> tuple[AlertView, ...]:
        listed = self.mediator.send(ListAlerts(unseen_only=unseen_only))
        assert isinstance(listed, Ok), listed
        return listed.value
