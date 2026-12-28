"""Plan versions through the real mediator and SQLite, with fake connectors, a fake clock and a fake alert channel."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import UUID

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_offer_refresher
from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.queries.list_alerts import AlertView, ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import HealthReason, SourceHealth
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.application.commands.create_buy_plan import BuyPlanCreated, CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList, ShoppingListReplanned
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponVerification
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
TERABYTE = Source(SourceId("terabyte"), "Terabyte")
SOURCES = {source.name: source for source in (KABUM, PICHAU, TERABYTE)}


def at(hour: int, minute: int = 0, *, day: int = 28, month: int = 12, year: int = 2026) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=BUSINESS_TIME_ZONE)


@dataclass
class Offer:
    source: Source
    external_id: str
    price: str
    stock: int | None = None
    listing: Listing | None = None
    seen_at: datetime | None = None
    refresh_failure: ConnectorFailure | None = None


@dataclass
class PlanVersionsWorld:
    database_file: Path
    pichau_days: tuple[int, int] = (1, 2)
    clock: FakeClock = field(default_factory=lambda: FakeClock(at(12)))
    channel: FakeAlertChannel = field(default_factory=lambda: FakeAlertChannel("windows"))
    products: dict[str, str] = field(default_factory=dict)
    offers: dict[str, Offer] = field(default_factory=dict)
    coupons: tuple[Coupon, ...] = ()
    fakes: dict[Source, FakeSourceConnector] = field(default_factory=dict)
    list_ids: dict[str, str] = field(default_factory=dict)
    results: dict[str, Result[ShoppingListReplanned, object]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.engine = create_database_engine(self.database_file)
        upgrade_database(self.engine)
        self.fakes = {source: FakeSourceConnector() for source in (KABUM, PICHAU, TERABYTE)}
        self.connectors = InMemorySourceConnectors(self.fakes)
        self.listings = SqliteListingRepository(self.engine)
        self.runs = SqliteCollectionRunRepository(self.engine)
        self.mediator = self.build()

    def build(self) -> Mediator:
        rates = [SourceShippingRate(source.name, Money.zero()) for source in (KABUM, PICHAU, TERABYTE)]
        estimates = [
            SourceShippingEstimate("Kabum", Money.zero(), 1, 2),
            SourceShippingEstimate("Pichau", Money.zero(), *self.pichau_days),
            SourceShippingEstimate("Terabyte", Money.zero(), 1, 2),
        ]
        return build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=build_collected_offer_catalog(self.engine, list(SOURCES.values()), rates, estimates),
            coupon_catalog=InMemoryCouponCatalog(self.coupons),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=self.connectors,
            alert_channels=(self.channel,),
            offer_refresher=build_offer_refresher(self.engine, self.connectors, self.clock),
        )

    def restart(self) -> None:
        self.mediator = self.build()

    def product(self, name: str) -> str:
        if name not in self.products:
            product = Product(ProductId.new(), name)
            assert SqliteProductRepository(self.engine).add(product) == Ok(None)
            self.products[name] = str(product.product_id.value)
        return self.products[name]

    def offer(
        self,
        key: str,
        source: str,
        product: str,
        price: str,
        *,
        age: timedelta = timedelta(minutes=30),
        stock: int | None = None,
    ) -> Offer:
        """A stored listing last seen `age` ago; a later refresh of it, by default, answers the same price now."""
        offer = Offer(SOURCES[source], key, price, stock, seen_at=self.clock.now() - age)
        observation = self._observation(offer, offer.seen_at)  # type: ignore[arg-type]
        listing = Listing.first_seen(observation).linked_to(self.product(product))
        run = CollectionRun.start(offer.source.source_id, observation.seen_at)
        self.runs.add(run)
        self.listings.record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))
        offer.listing = listing
        self.offers[key] = offer
        return offer

    def _observation(self, offer: Offer, seen_at: datetime) -> ObservedListing:
        source = offer.source
        return ObservedListing(
            source_id=source.source_id,
            external_id=offer.external_id,
            seller=Seller(source.source_id.value, source.name),
            url=f"https://{source.source_id.value}.example/{offer.external_id}",
            title=offer.external_id,
            condition=Condition.NEW,
            card_price=Money.of(offer.price),
            pix_price=None,
            stock=offer.stock,
            seen_at=seen_at,
        )

    def script_refreshes(self) -> None:
        for offer in self.offers.values():
            assert offer.listing is not None
            answer: Result[ObservedListing, ConnectorFailure] = (
                Err(offer.refresh_failure)
                if offer.refresh_failure is not None
                else Ok(self._observation(offer, self.clock.now()))
            )
            self.fakes[offer.source].answer_refresh(offer.listing.key, answer)

    def collect(self, *source_names: str) -> None:
        """A monitoring run's collection: the listed sources read all their open listings."""
        self.script_refreshes()
        sources = tuple(SOURCES[name].source_id.value for name in source_names)
        assert isinstance(self.mediator.send(CollectOffers(sources=sources)), Ok)

    def run(
        self, hour: int, minute: int, source_name: str | None = None, key: str | None = None, **found: object
    ) -> None:
        """A monitoring run at the given time: what it finds is stored, every source is read, every list re-planned."""
        self.clock.set(at(hour, minute))
        if key is not None:
            offer = self.offers[key]
            assert source_name is None or offer.source.name == source_name
            offer.price = str(found.get("price", offer.price))
            offer.stock = found.get("stock")  # type: ignore[assignment]
        self.collect(*SOURCES)
        self.results = {name: self.replan(name) for name in self.list_ids}

    def pichau_needs(self, business_days: int) -> None:
        self.pichau_days = (business_days, 0)
        self.restart()

    def block(self, source_name: str) -> None:
        source = SOURCES[source_name]
        run = CollectionRun.start(source.source_id, self.clock.now())
        self.runs.add(run)
        SqliteSourceHealthRepository(self.engine).save(
            SourceHealth(
                source.source_id,
                ConnectorHealth.BLOCKED,
                HealthReason.HUMAN_CHECK,
                False,
                self.clock.now(),
                self.clock.now(),
                run.run_id,
                0,
            )
        )

    def refreshed_keys(self) -> list[str]:
        return [call.external_id for fake in self.fakes.values() for call in fake.calls if hasattr(call, "external_id")]

    def clear_calls(self) -> None:
        for fake in self.fakes.values():
            fake.calls.clear()

    def plan(
        self,
        name: str,
        *lines: tuple[str, str],
        mode: str = "purchase",
        deadline: date | None = None,
    ) -> BuyPlanCreated:
        self.script_refreshes()
        shopping_lines = tuple(ShoppingListLine(label, 1, (self.product(product),)) for label, product in lines)
        result = self.mediator.send(CreateBuyPlan(name, shopping_lines, mode=mode, deadline=deadline))  # type: ignore[arg-type]
        assert isinstance(result, Ok), result
        self.list_ids[name] = str(result.value.shopping_list_id)
        return result.value

    def list_id(self, name: str) -> UUID:
        return UUID(self.list_ids[name])

    def mark(self, name: str) -> None:
        result = self.mediator.send(MarkListToBuy(self.list_id(name), "victor"))
        assert isinstance(result, Ok), result

    def replan(self, name: str) -> Result[ShoppingListReplanned, object]:
        return self.mediator.send(ReplanShoppingList(self.list_id(name)))

    def view(self, plan_id: UUID) -> BuyPlanView:
        result = self.mediator.send(GetPlan(plan_id))
        assert isinstance(result, Ok), result
        return result.value

    def summaries(self, name: str) -> list[BuyPlanSummary]:
        result = self.mediator.send(ListPlans())
        assert isinstance(result, Ok)
        found = [summary for summary in result.value if str(summary.shopping_list_id) == self.list_ids[name]]
        return sorted(found, key=lambda summary: summary.version)

    def alerts(self, alert_type: str | None = None, *, open_only: bool = False) -> list[AlertView]:
        result = self.mediator.send(ListAlerts())
        assert isinstance(result, Ok)
        return [
            alert
            for alert in result.value
            if (alert_type is None or alert.type == alert_type) and (not open_only or alert.cleared_at is None)
        ]

    def coupon(self, code: str, discount: str, expires_at: datetime) -> None:
        self.coupons = (
            *self.coupons,
            Coupon(
                CouponCode(code),
                OrderGroup("Kabum"),
                AmountOff(Money.of(discount)),
                expires_at=expires_at,
                verification=CouponVerification.VERIFIED,
            ),
        )
        self.restart()


def a_failure(kind: FailureKind = FailureKind.TIMEOUT) -> ConnectorFailure:
    return ConnectorFailure(kind, "the page did not answer")
