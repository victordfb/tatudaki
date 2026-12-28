import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator, build_offer_refresher
from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.commands.report_plan_state import PlanStateReported, ReportPlanState
from cava.core.alerts.application.queries.list_alerts import ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.collection.domain.collection_run import CollectionRun
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.ports.offer_refresher import REFRESH_AFTER, OfferRefresh
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.values import Condition as PlanningCondition
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.collected_offer_refresher import CollectedOfferRefresher
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 28, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = Source(SourceId("kabum"), "Kabum")
LIST_ID = uuid.UUID("01900000-0000-7000-8000-000000000001")


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


class SpyRefresher:
    def __init__(self) -> None:
        self.calls = 0

    def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
        self.calls += 1
        return OfferRefresh(True, ("Kabum",))


def mediator_with(
    engine: Engine, refresher: SpyRefresher | None = None, channel: FakeAlertChannel | None = None
) -> Mediator:
    group = OrderGroup("Kabum")
    offer = Offer(
        offer_id=OfferId("kabum-fan"),
        product_id=ProductId("fan"),
        order_group=group,
        condition=PlanningCondition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("50.00")}),
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )
    return build_mediator(
        engine=engine,
        clock=FakeClock(NOW),
        offer_catalog=InMemoryOfferCatalog((offer,), (ShippingRule(group, Money.zero()),)),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({KABUM: FakeSourceConnector()}),
        offer_refresher=refresher,
        alert_channels=(channel,) if channel else (),
    )


def test_without_a_refresher_a_purchase_plan_is_made_with_no_refresh_note(engine: Engine) -> None:
    mediator = mediator_with(engine)

    created = mediator.send(CreateBuyPlan("Fans", (ShoppingListLine("Fan", 1, ("fan",)),)))

    assert isinstance(created, Ok)
    plan = mediator.send(GetPlan(created.value.buy_plan_id))
    assert isinstance(plan, Ok)
    assert (plan.value.refresh_failed_sources, plan.value.refresh_notice) == (None, None)
    assert (plan.value.version, plan.value.status) == (1, "current")


def test_a_refresher_given_to_the_mediator_is_asked_for_purchase_plans_only(engine: Engine) -> None:
    refresher = SpyRefresher()
    mediator = mediator_with(engine, refresher)

    purchase = mediator.send(CreateBuyPlan("Fans", (ShoppingListLine("Fan", 1, ("fan",)),)))
    quote = mediator.send(CreateBuyPlan("Fans?", (ShoppingListLine("Fan", 1, ("fan",)),), mode="quote"))

    assert refresher.calls == 1
    assert isinstance(purchase, Ok)
    assert isinstance(quote, Ok)
    view = mediator.send(GetPlan(purchase.value.buy_plan_id))
    assert isinstance(view, Ok)
    assert view.value.refresh_failed_sources == ("Kabum",)
    assert view.value.refresh_notice == "Não foi possível atualizar Kabum; usadas ofertas com menos de 24 h"
    other = mediator.send(GetPlan(quote.value.buy_plan_id))
    assert isinstance(other, Ok)
    assert other.value.refresh_failed_sources is None


def test_the_report_plan_state_command_is_registered_and_raises_through_the_alert_channels(engine: Engine) -> None:
    channel = FakeAlertChannel("windows")
    mediator = mediator_with(engine, channel=channel)

    reported = mediator.send(
        ReportPlanState(LIST_ID, "Upgrade", 2, False, False, "new_version", 1, "9800.00", "9529.99", ("total_changed",))
    )

    assert reported == Ok(PlanStateReported(("plan_version", "deadline_not_met", "plan_incomplete"), ()))
    alerts = mediator.send(ListAlerts())
    assert isinstance(alerts, Ok)
    assert sorted(alert.type for alert in alerts.value) == ["deadline_not_met", "plan_incomplete", "plan_version"]
    assert [alert.type.value for alert in channel.sent].count("plan_version") == 1


def test_build_offer_refresher_reads_the_stale_listings_of_the_database_through_the_given_connectors(
    engine: Engine,
) -> None:
    fake = FakeSourceConnector()
    connectors = InMemorySourceConnectors({KABUM: fake})
    listings = SqliteListingRepository(engine)
    observation = ObservedListing(
        source_id=KABUM.source_id,
        external_id="fan-1",
        seller=Seller("kabum", "Kabum"),
        url="https://kabum.example/fan-1",
        title="Fan",
        condition=Condition.NEW,
        card_price=Money.of("50.00"),
        pix_price=None,
        stock=None,
        seen_at=NOW - timedelta(hours=3),
    )
    listing = Listing.first_seen(observation).linked_to("fan")
    run = CollectionRun.start(KABUM.source_id, NOW - timedelta(hours=3))
    SqliteCollectionRunRepository(engine).add(run)
    listings.record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))
    fake.answer_refresh(listing.key, Ok(replace(observation, card_price=Money.of("45.00"), seen_at=NOW)))
    refresher = build_offer_refresher(engine, connectors, FakeClock(NOW))

    outcome = refresher.refresh(frozenset({ProductId("fan")}), REFRESH_AFTER, NOW)

    assert isinstance(refresher, CollectedOfferRefresher)
    assert outcome == OfferRefresh(True, ())
    assert fake.calls == [listing.key]
    newest = listings.newest_trusted_snapshots_of({listing.listing_id})[listing.listing_id]
    assert newest.card_price == Money.of("45.00")
