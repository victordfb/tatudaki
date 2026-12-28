"""Watchlist alerts through the real mediator and SQLite: scripted offers, fake clock, fake alert channel."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.queries.list_alerts import AlertView, ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition as ListingCondition
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.infrastructure.inline_run_launcher import InlineRunLauncher
from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    ItemIdentifiers,
    ShoppingListLine,
)
from cava.core.planning.domain.coupon import Coupon, CouponCode, CouponVerification, PercentOff
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.commands.add_watchlist_item import AddWatchlistItem
from cava.core.watchlists.application.queries.list_watchlists import ListWatchlists, WatchlistsView
from tests.monitoring_world import sao_paulo

KABUM = SourceId("kabum")
RTX_EAN = "7891234567895"


class BlockedConnector(FakeSourceConnector):
    """A source whose every search shows a human-verification page."""

    def search(self, query):
        return Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "the page asked for a human check"))


class ScriptedCouponCatalog(InMemoryCouponCatalog):
    """The coupons planning applies; a test replaces them between runs."""

    def __init__(self) -> None:
        super().__init__()
        self.coupons: tuple[Coupon, ...] = ()

    def coupons_for(self, order_groups, at):
        return tuple(coupon for coupon in self.coupons if coupon.order_group in order_groups)


class ScriptedOfferCatalog(InMemoryOfferCatalog):
    """An in-memory catalog whose offers a test can replace between runs."""

    def __init__(self, shipping_rules: tuple[ShippingRule, ...]) -> None:
        super().__init__((), shipping_rules)
        self.offers: tuple[Offer, ...] = ()

    def offers_for(self, product_ids, quotes=None):
        return tuple(offer for offer in self.offers if offer.product_id in product_ids)


@dataclass
class WatchlistStack:
    database_file: Path
    channel: FakeAlertChannel = field(default_factory=lambda: FakeAlertChannel("windows"))
    clock: FakeClock = field(default_factory=lambda: FakeClock(sao_paulo(28, 8)))
    catalog: ScriptedOfferCatalog = field(
        default_factory=lambda: ScriptedOfferCatalog((ShippingRule(OrderGroup("Kabum"), Money.zero()),))
    )
    coupon_catalog: ScriptedCouponCatalog = field(default_factory=ScriptedCouponCatalog)
    engine: Engine = field(init=False)
    mediator: Mediator = field(init=False)
    run_listener: object | None = None
    blocked_source: bool = False
    _offer_count: int = 0

    def __post_init__(self) -> None:
        self.engine = create_database_engine(self.database_file)
        upgrade_database(self.engine)

    def start(self) -> None:
        execute = lambda run_id: self.mediator.send(ExecuteMonitoringRun(run_id))  # noqa: E731
        connectors: dict[Source, FakeSourceConnector] = {_KABUM_SOURCE: FakeSourceConnector()}
        if self.blocked_source:
            connectors[_PICHAU_SOURCE] = BlockedConnector()
        self.mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=self.catalog,
            coupon_catalog=self.coupon_catalog,
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors(connectors),
            run_launcher=InlineRunLauncher(execute),
            run_listener=self.run_listener,  # type: ignore[arg-type]
            alert_channels=(self.channel,),
        )

    def watch(self, ean: str = RTX_EAN, target: str | None = None) -> UUID:
        added = self.mediator.send(AddWatchlistItem(ean=ean, target_price=None if target is None else Money.of(target)))
        assert isinstance(added, Ok), added
        return added.value.product_id

    def offer(self, product_id: UUID, price: str, seen_at: datetime | None = None, source: str = "Kabum") -> None:
        self._offer_count += 1
        self.catalog.offers = (
            *[
                o
                for o in self.catalog.offers
                if o.product_id.value != str(product_id) or o.order_group.source != source
            ],
            Offer(
                OfferId(f"offer-{self._offer_count}"),
                ProductId(str(product_id)),
                OrderGroup(source),
                Condition.NEW,
                {PaymentMethod.CARD: Money.of(price)},  # type: ignore[arg-type]
                None,
                None,
                seen_at or self.clock.now(),
                None,
            ),
        )

    def no_offers(self) -> None:
        self.catalog.offers = ()

    def saved_list(self, name: str, *product_ids: UUID) -> BuyPlanCreated:
        lines = tuple(ShoppingListLine(f"part {n}", 1, (str(p),)) for n, p in enumerate(product_ids))
        created = self.mediator.send(CreateBuyPlan(name, lines))
        assert isinstance(created, Ok), created
        return created.value

    def saved_list_of_new_product(self, name: str, ean: str = "0730143314442") -> tuple[BuyPlanCreated, UUID]:
        """A saved list whose only part is a product Cava learns from its EAN; no offer yet, so no plan buys it."""
        line = ShoppingListLine("part", 1, accepted_items=(ItemIdentifiers(ean=ean),))
        created = self.mediator.send(CreateBuyPlan(name, (line,)))
        assert isinstance(created, Ok), created
        [resolution] = created.value.line_resolutions
        return created.value, UUID(resolution.accepted_products[0])

    def history(self, product_id: UUID, *points: tuple[datetime, str]) -> None:
        """Past prices of a new Kabum listing linked to the product, one collection run each."""
        listings, runs = SqliteListingRepository(self.engine), SqliteCollectionRunRepository(self.engine)
        listing = Listing(
            ListingId.new(),
            KABUM,
            f"history-{product_id}",
            Seller("kabum", "Kabum"),
            "https://kabum.example/history",
            "Item",
            ListingCondition.NEW,
            product_id=str(product_id),
            closed_at=points[-1][0],  # closed, so that the run does not refresh it
        )
        for seen_at, price in points:
            run = CollectionRun.start(KABUM, seen_at)
            runs.add(run)
            listings.record(
                listing, PriceSnapshot(listing.listing_id, run.run_id, Money.of(price), None, None, seen_at)
            )

    def verified_coupon(self, code: str, percent: str = "10", source: str = "Kabum") -> None:
        """The coupon is stored and verified now in Discounts, and planning applies it from the next run."""
        added = self.mediator.send(AddCoupon(source=source, code=code, recorded_by="tester", percent=Decimal(percent)))
        assert isinstance(added, Ok), added
        verified = self.mediator.send(VerifyCoupon(added.value, "tester"))
        assert isinstance(verified, Ok), verified
        self.coupon_catalog.coupons = (
            *self.coupon_catalog.coupons,
            Coupon(
                CouponCode(code),
                OrderGroup(source),
                PercentOff(Decimal(percent)),
                verification=CouponVerification.VERIFIED,
            ),
        )

    def run(self, after: timedelta = timedelta(hours=3)) -> MonitoringRunView:
        self.clock.advance(after)
        started = self.mediator.send(RunMonitoringNow())
        assert isinstance(started, Ok), started
        return started.value

    def alerts(self, alert_type: str | None = None, *, open_only: bool = False) -> tuple[AlertView, ...]:
        listed = self.mediator.send(ListAlerts(alert_type=alert_type, open_only=open_only))
        assert isinstance(listed, Ok), listed
        return listed.value

    def watchlists(self) -> WatchlistsView:
        listed = self.mediator.send(ListWatchlists())
        assert isinstance(listed, Ok), listed
        return listed.value

    def references(self) -> Mapping[UUID, Money]:
        view = self.watchlists()
        return {s.shopping_list_id: s.reference_total for s in view.saved_lists if s.reference_total is not None}


from cava.core.collection.domain.source import Source  # noqa: E402

_KABUM_SOURCE = Source(KABUM, "Kabum")
_PICHAU_SOURCE = Source(SourceId("pichau"), "Pichau")
