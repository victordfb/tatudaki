from dataclasses import dataclass
from pathlib import Path
from typing import Never
from uuid import uuid7

import pytest

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_source_connectors
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import (
    CollectOffers,
    InvalidCollectionRequest,
    OffersCollected,
)
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem, ReviewItemNotFound
from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.commands.resolve_products import (
    ProductsResolved,
    RequestedItem,
    ResolvedLine,
    ResolveProducts,
)
from cava.core.identification.application.queries.find_products import FindProducts, FoundLine, ProductsFound
from cava.core.identification.application.queries.list_review_items import ListReviewItems
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.text_match import TextMatchPolicy
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, InvalidShoppingList, ShoppingListLine
from cava.core.planning.application.queries.coverage_report import CoverageReport
from cava.core.planning.application.queries.get_plan import GetPlan, PlanNotFound
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList, UnreadableShoppingList
from cava.core.planning.domain.source_shipping import SourceShippingRate
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered, Query
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok


@dataclass(frozen=True, slots=True)
class NobodyHandlesThisQuery(Query[str, Never]):
    pass


@pytest.fixture
def mediator(tmp_path: Path) -> Mediator:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return build_mediator(
        engine=engine,
        clock=SaoPauloClock(),
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
    )


def test_build_mediator_returns_a_working_mediator(mediator: Mediator) -> None:
    assert mediator.send(NobodyHandlesThisQuery()) == Err(NoHandlerRegistered(NobodyHandlesThisQuery))


def test_list_plans_is_registered(mediator: Mediator) -> None:
    assert mediator.send(ListPlans()) == Ok(())


def test_get_plan_is_registered(mediator: Mediator) -> None:
    buy_plan_id = uuid7()

    assert mediator.send(GetPlan(buy_plan_id)) == Err(PlanNotFound(buy_plan_id))


def test_create_buy_plan_is_registered(mediator: Mediator) -> None:
    assert mediator.send(CreateBuyPlan(" ", ())) == Err(
        InvalidShoppingList(("the shopping list name is blank", "the shopping list has no lines"))
    )


def test_collect_offers_is_registered(mediator: Mediator) -> None:
    assert mediator.send(CollectOffers()) == Ok(OffersCollected(()))
    assert mediator.send(CollectOffers(sources=("kabum",))) == Err(InvalidCollectionRequest(("unknown source kabum",)))


def test_list_sources_health_is_registered(mediator: Mediator) -> None:
    assert mediator.send(ListSourcesHealth()) == Ok(())


def test_identify_product_is_registered(mediator: Mediator) -> None:
    unknown = uuid7()

    assert mediator.send(IdentifyProduct()) == Ok(ListingsIdentified(()))
    assert mediator.send(IdentifyProduct((unknown,))) == Err(UnknownListings((unknown,)))


def test_resolve_products_is_registered(mediator: Mediator) -> None:
    assert mediator.send(ResolveProducts(())) == Ok(ProductsResolved(()))

    resolved = mediator.send(ResolveProducts(((RequestedItem(),),)))

    assert isinstance(resolved, Ok)
    [line] = resolved.value.lines
    assert line == ResolvedLine(rejection="no_usable_identifier", detail=line.detail)


def test_read_shopping_list_is_registered(mediator: Mediator) -> None:
    unreadable = UnreadableShoppingList(("the list has no lines",))

    assert mediator.send(ReadShoppingList("")) == Err(unreadable)
    assert unreadable.message == "unreadable shopping list: the list has no lines"


def test_find_products_is_registered(mediator: Mediator) -> None:
    assert mediator.send(FindProducts(())) == Ok(ProductsFound(()))

    found = mediator.send(FindProducts(((RequestedItem(),),)))

    assert isinstance(found, Ok)
    [line] = found.value.lines
    assert line == FoundLine(rejection="no_usable_identifier", detail=line.detail)


def test_coverage_report_is_registered(mediator: Mediator) -> None:
    unreadable = UnreadableShoppingList(("the list has no lines",))

    assert mediator.send(CoverageReport("")) == Err(unreadable)

    result = mediator.send(CoverageReport("qty;EAN;MPN;brand;model;alternatives;used_allowed\n1;;;AMD;Ryzen;;\n"))

    assert isinstance(result, Ok)
    assert result.value.summary == "0/1 found on 0 sources"
    assert [line.problem for line in result.value.lines] == ["no_products"]


def test_the_coverage_report_names_the_registered_sources(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    kabum, pichau = Source(SourceId("kabum"), "Kabum"), Source(SourceId("pichau"), "Pichau")
    mediator = build_mediator(
        engine=engine,
        clock=SaoPauloClock(),
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({kabum: FakeSourceConnector(), pichau: FakeSourceConnector()}),
    )

    result = mediator.send(CoverageReport("qty;EAN;MPN;brand;model;alternatives;used_allowed\n1;;;AMD;Ryzen;;\n"))

    assert isinstance(result, Ok)
    assert [(each.source, each.lines_found) for each in result.value.by_source] == [("Kabum", 0), ("Pichau", 0)]
    assert result.value.summary == "0/1 found on 2 sources"
    engine.dispose()


def test_answer_review_item_is_registered(mediator: Mediator) -> None:
    unknown = uuid7()

    assert mediator.send(AnswerReviewItem(unknown, "ignore")) == Err(ReviewItemNotFound(unknown))


def test_list_review_items_is_registered(mediator: Mediator) -> None:
    assert mediator.send(ListReviewItems()) == Ok(())


@pytest.mark.parametrize(
    ("policy", "outcome"),
    [
        (None, "doubtful"),
        (TextMatchPolicy(candidate_from=100), "unmatched"),
        (TextMatchPolicy(auto_confirm_above=85), "linked"),
    ],
)
def test_the_text_match_policy_can_be_given(tmp_path: Path, policy: TextMatchPolicy | None, outcome: str) -> None:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    product = Product(ProductId.new(), "Cooler Alfa Bravo Azul", ProductIdentifiers.from_texts((), "Alfa", "Bravo"))
    assert SqliteProductRepository(engine).add(product) == Ok(None)
    source, listing_id = SourceId("kabum"), ListingId.new()
    title = "Cooler Alfa Bravo Azul Claro" if outcome == "linked" else "Cooler Alfa Bravo Verde"
    SqliteListingRepository(engine).save(
        Listing(listing_id, source, "1", Seller("kabum", "Kabum"), "https://shop.example/1", title, Condition.NEW)
    )
    mediator = build_mediator(
        engine=engine,
        clock=SaoPauloClock(),
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
        text_match_policy=policy,
    )

    result = mediator.send(IdentifyProduct())

    assert isinstance(result, Ok)
    assert [entry.outcome for entry in result.value.listings] == [outcome]


def test_every_source_is_registered_in_order(tmp_path: Path) -> None:
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), SaoPauloClock())

    assert connectors.sources() == (
        Source(SourceId("kabum"), "Kabum"),
        Source(SourceId("pichau"), "Pichau"),
        Source(SourceId("terabyte"), "Terabyte"),
        Source(SourceId("mercado-livre"), "Mercado Livre"),
        Source(SourceId("amazon-br"), "Amazon BR"),
        Source(SourceId("magazine-luiza"), "Magazine Luiza"),
    )


def test_a_mediator_can_plan_from_collected_data(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    kabum = Source(SourceId("kabum"), "Kabum")
    catalog = build_collected_offer_catalog(engine, [kabum], [SourceShippingRate("Kabum", Money.of("25.00"))])
    mediator = build_mediator(
        engine=engine,
        clock=SaoPauloClock(),
        offer_catalog=catalog,
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
    )

    created = mediator.send(CreateBuyPlan("Upgrade", (ShoppingListLine("SSD", 1, (str(uuid7()),)),)))

    assert isinstance(created, Ok)
    view = mediator.send(GetPlan(created.value.buy_plan_id))
    assert isinstance(view, Ok)
    assert [line.reason for line in view.value.unfulfillable_lines] == ["no_offers"]
    assert (view.value.listings_awaiting_review, view.value.awaiting_review_notice) == (0, None)


def test_a_shipping_rate_of_a_source_that_is_not_registered_is_refused(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "cava.db")

    with pytest.raises(ValueError, match="unknown source Kabum"):
        build_collected_offer_catalog(engine, [], [SourceShippingRate("Kabum", Money.zero())])
