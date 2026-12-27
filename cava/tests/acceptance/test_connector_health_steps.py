from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, SourceRunOutcome
from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth, SourceHealthView
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage, PageReader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MERCADO_LIVRE,
    MercadoLivreConnector,
)
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE, TerabyteConnector
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import PlanProblem
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import Condition as PlanningCondition
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money, format_brl
from cava.core.shared_kernel.result import Ok, Result
from tests.conftest import changed, kabum_page, mercado_livre_page, pichau_page, terabyte_page
from tests.mercado_livre_pages import PRODUCT, PRODUCT_URL, SELLERS_TWO, SELLERS_URL, SITE

scenarios("connector_health.feature")

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SEARCH = "ryzen"
NEW_LAYOUT = "<main><p>Novo layout</p></main>"
CONNECTORS: Mapping[Source, Callable[[PageReader], SourceConnector]] = {
    KABUM: KabumConnector,
    PICHAU: PichauConnector,
    TERABYTE: TerabyteConnector,
    MERCADO_LIVRE: MercadoLivreConnector,
}
SOURCES = {source.name: source for source in CONNECTORS}
SITES = {
    KABUM: "https://www.kabum.com.br",
    PICHAU: "https://www.pichau.com.br",
    TERABYTE: "https://www.terabyteshop.com.br",
}
KABUM_URL = f"{SITES[KABUM]}/produto/520369/exemplo"
TERABYTE_URL = f"{SITES[TERABYTE]}/produto/21621/exemplo"
RTX_URL = f"{SITES[TERABYTE]}/produto/21700/exemplo"
MERCADO_LIVRE_SEARCH_URL = f"https://lista.mercadolivre.com.br/{SEARCH}"
PRODUCT_ID = ProductId("part")


class SavedSites:
    """A `PageLoader` over the pages given by the test, in fake time; an unknown address is an error."""

    user_agent = "Chrome"

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self._pages: dict[str, tuple[str, int, str]] = {}
        self.loads: list[str] = []
        self.now = 0.0

    def serve(self, url: str, html: str, *, status: int = 200, final_url: str | None = None) -> None:
        self._pages[url] = (html, status, final_url or url)

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        self.loads.append(url)
        html, status, final_url = self._pages[url]
        return Ok(LoadedPage(url, final_url, status, html, self._clock.now()))

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        return Ok(RobotsAnswer(200, "User-agent: *\nDisallow: /gz/\n"))

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FreshConnectors:
    """Like the real `SourceConnectors`: a new reader and a new connector for each run, over the source's pacer."""

    def __init__(self, sites: SavedSites) -> None:
        self._sites = sites
        self._pacers = {
            source.source_id: PagePacer(monotonic=lambda: sites.now, sleep=sites.sleep) for source in CONNECTORS
        }

    def sources(self) -> tuple[Source, ...]:
        return tuple(CONNECTORS)

    @contextmanager
    def open(self, source_id: SourceId) -> Iterator[SourceConnector]:
        reader = PolitePageReader(self._sites, self._pacers[source_id])
        yield next(build(reader) for source, build in CONNECTORS.items() if source.source_id == source_id)


@dataclass
class World:
    """Collection through the real mediator, database, connectors and page reader, over saved pages."""

    engine: Engine
    clock: FakeClock
    sites: SavedSites
    mediator: Mediator
    pichau_slugs: tuple[str, ...] = ()
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    def collect(self, *searches: str) -> None:
        self.clock.advance(timedelta(hours=3))
        self.sites.loads.clear()
        result = self.mediator.send(CollectOffers(searches))
        assert isinstance(result, Ok)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    def outcome(self, source: Source) -> SourceRunOutcome:
        return self.outcomes[source.source_id.value]

    def health(self) -> dict[str, SourceHealthView]:
        """By display name, as planning needs it."""
        result = self.mediator.send(ListSourcesHealth())
        assert isinstance(result, Ok)
        return {view.name: view for view in result.value}

    def newest_snapshots(self, source: Source) -> list[PriceSnapshot]:
        listings = SqliteListingRepository(self.engine)
        return [
            listings.snapshots_of(listing.listing_id)[-1] for listing in listings.open_listings_of(source.source_id)
        ]

    def usable_offers(self, source: Source, *, after: timedelta = timedelta()) -> list[Offer]:
        """The offers a plan made now, or later, could buy; built from the stored data as #20 will do it."""
        listings = SqliteListingRepository(self.engine)
        offers = [
            offer
            for each in CONNECTORS
            for listing in listings.open_listings_of(each.source_id)
            for offer in _offers_of(each, listing.seller.public_name, listings.snapshots_of(listing.listing_id)[-1])
        ]
        stale_sources = frozenset(name for name, view in self.health().items() if view.offers_are_stale)
        problem = PlanProblem.build(
            [Line(1, "Part", Quantity(1), (PRODUCT_ID,), used_allowed=True, refs=())],
            offers,
            [ShippingRule(group, Money.zero()) for group in {offer.order_group for offer in offers}],
            planned_at=self.clock.now() + after,
            failing_sources=stale_sources,
        )
        assert isinstance(problem, Ok)
        return [offer for offer in problem.value.offers if offer.order_group.source == source.name]

    def has_pichau_products(self, count: int) -> None:
        self.pichau_slugs = tuple(f"peca-{number}" for number in range(1, count + 1))
        self.serve_pichau()

    def serve_pichau(self) -> None:
        for slug in self.pichau_slugs:
            page = changed(pichau_page("product_ryzen_5_7600"), '"sku": "PCH-RYZEN-7600",', f'"sku": "{slug}",')
            page = changed(page, '"url_key": "processador-amd-ryzen-5-7600",', f'"url_key": "{slug}",')
            self.sites.serve(pichau_url(slug), page)
        self.pichau_finds(SEARCH, *self.pichau_slugs[:5])

    def pichau_finds(self, search: str, *slugs: str) -> None:
        links = "".join(f'<a data-cy="list-product" href="{pichau_url(slug)}">x</a>' for slug in slugs)
        self.sites.serve(pichau_search_url(search), f"<main>{links}</main>")

    def serve_kabum(self) -> None:
        self.sites.serve(f"{SITES[KABUM]}/busca/{SEARCH}", f'<main><a href="{KABUM_URL}">x</a></main>')
        self.sites.serve(KABUM_URL, kabum_page("product_ryzen_5_7600"))

    def serve_terabyte(self, url: str = TERABYTE_URL, html: str = terabyte_page("product_ryzen_5_7600")) -> None:
        self.sites.serve(f"{SITES[TERABYTE]}/busca?str={SEARCH}", f'<main><a href="{url}">x</a></main>')
        self.sites.serve(url, html)

    def serve_mercado_livre(self) -> None:
        self.sites.serve(MERCADO_LIVRE_SEARCH_URL, f'<main><a href="{PRODUCT_URL}">x</a></main>')
        self.sites.serve(PRODUCT_URL, PRODUCT)
        self.sites.serve(SELLERS_URL, SELLERS_TWO)


def pichau_url(slug: str) -> str:
    return f"{SITES[PICHAU]}/{slug}"


def pichau_search_url(search: str) -> str:
    return f"{SITES[PICHAU]}/search?q={search}"


def rtx_page(price: str) -> str:
    page = terabyte_page("product_card_only").replace("Fonte Exemplo 850W, 80 Plus Gold, Modular", "RTX 4070 Super")
    page = changed(page, '"price": 899.00', f'"price": {price}')
    return changed(page, "R$ 899,00", format_brl(Money.of(price)))


def _offers_of(source: Source, seller: str, snapshot: PriceSnapshot) -> list[Offer]:
    """None for a suspect price (D7)."""
    shown = {PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}
    if snapshot.suspect or not any(shown.values()):
        return []
    return [
        Offer(
            offer_id=OfferId(str(snapshot.listing_id.value)),
            product_id=PRODUCT_ID,
            order_group=OrderGroup(source.name, seller if source == MERCADO_LIVRE else None),
            condition=PlanningCondition.NEW,
            unit_prices=frozendict({method: price for method, price in shown.items() if price is not None}),
            stock=snapshot.stock,
            per_customer_limit=None,
            seen_at=snapshot.seen_at,
            expected_arrival=None,
        )
    ]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock = FakeClock(NOW)
    sites = SavedSites(clock)
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=FreshConnectors(sites),
    )
    world = World(engine, clock, sites, mediator)
    # What a scenario does not mention finds nothing.
    sites.serve(f"{SITES[KABUM]}/busca/{SEARCH}", kabum_page("search_no_results"))
    sites.serve(pichau_search_url(SEARCH), pichau_page("search_no_results"))
    sites.serve(f"{SITES[TERABYTE]}/busca?str={SEARCH}", terabyte_page("search_no_results"))
    sites.serve(MERCADO_LIVRE_SEARCH_URL, mercado_livre_page("search_no_results"))
    yield world
    engine.dispose()


@given("Pichau has 50 open listings and its last run gave 48 results")
def fifty_listings(world: World) -> None:
    world.has_pichau_products(50)
    for first in range(0, 50, 5):  # a search opens at most 5 products
        world.pichau_finds(SEARCH, *world.pichau_slugs[first : first + 5])
        world.collect(SEARCH)
    for slug in (world.pichau_slugs[9], world.pichau_slugs[29]):
        world.sites.serve(pichau_url(slug), NEW_LAYOUT)
    world.collect()
    outcome = world.outcome(PICHAU)
    assert (outcome.status, outcome.snapshots, outcome.failed_reads) == ("completed", 48, 2)
    assert outcome.health == "healthy"
    assert len(world.usable_offers(PICHAU)) == 50


@given("Kabum and Terabyte have 1 open listing each")
def one_listing_each(world: World) -> None:
    world.serve_kabum()
    world.serve_terabyte()
    world.collect(SEARCH)
    assert (world.outcome(KABUM).snapshots, world.outcome(TERABYTE).snapshots) == (1, 1)


@given("Pichau has 2 open listings")
def two_listings(world: World) -> None:
    world.has_pichau_products(2)
    world.collect(SEARCH)
    assert len(world.usable_offers(PICHAU)) == 2


@given("every source has recent offers")
def every_source_has_offers(world: World) -> None:
    world.has_pichau_products(1)
    world.serve_kabum()
    world.serve_terabyte()
    world.serve_mercado_livre()
    world.collect(SEARCH)
    assert [outcome.snapshots for outcome in world.outcomes.values()] == [1, 1, 1, 2]


@given("no Pichau page can be read any more")
def pichau_changes_its_layout(world: World) -> None:
    for url in (pichau_search_url(SEARCH), *map(pichau_url, world.pichau_slugs)):
        world.sites.serve(url, NEW_LAYOUT)


@given("no Mercado Livre page can be read any more")
def mercado_livre_changes_its_layout(world: World) -> None:
    for url in (MERCADO_LIVRE_SEARCH_URL, PRODUCT_URL, SELLERS_URL):
        world.sites.serve(url, NEW_LAYOUT)


@given("the search of Pichau finds nothing and both pages are gone")
def pichau_is_empty(world: World) -> None:
    world.sites.serve(pichau_search_url(SEARCH), pichau_page("search_no_results"))
    for slug in world.pichau_slugs:
        world.sites.serve(pichau_url(slug), pichau_page("product_not_found"), status=404)


@given(parsers.parse('Terabyte "RTX 4070 Super" has the last valid price {price}'))
def the_rtx(world: World, price: str) -> None:
    world.serve_terabyte(RTX_URL, rtx_page(price))
    world.collect(SEARCH)
    [snapshot] = world.newest_snapshots(TERABYTE)
    assert (snapshot.card_price, snapshot.suspect) == (Money.of(price), False)
    assert len(world.usable_offers(TERABYTE)) == 1


@given("the search of Mercado Livre now leads to a human check")
def mercado_livre_asks_for_a_person(world: World) -> None:
    check_url = f"{SITE}/gz/account-verification"
    world.sites.serve(MERCADO_LIVRE_SEARCH_URL, mercado_livre_page("verification"), final_url=check_url)


@given("every source is collected again")
@when("every source is collected again")
def every_source_is_collected(world: World) -> None:
    world.collect()


@when("every source is searched again")
def every_source_is_searched(world: World) -> None:
    world.collect(SEARCH)


@when(parsers.parse("a run reads {price}"))
def a_run_reads(world: World, price: str) -> None:
    world.serve_terabyte(RTX_URL, rtx_page(price))
    world.collect()


@when("the pages of Pichau are normal again and every source is collected again")
def pichau_recovers(world: World) -> None:
    world.serve_pichau()
    world.collect()


@when("the search of Mercado Livre leads to a human check in two more runs")
def two_human_checks(world: World) -> None:
    mercado_livre_asks_for_a_person(world)
    for _ in range(2):
        world.collect(SEARCH)
        only_the_search_page_was_loaded(world)


@when("the pages of Mercado Livre are normal again and every source is searched again")
def mercado_livre_recovers(world: World) -> None:
    world.serve_mercado_livre()
    world.collect(SEARCH)


@then(parsers.re(r"the Pichau run (?P<verb>completes|fails) with 0 results"))
def the_pichau_run_has_no_results(world: World, verb: str) -> None:
    outcome = world.outcome(PICHAU)
    assert (outcome.status, outcome.snapshots) == ("completed" if verb == "completes" else "failed", 0)


@then(parsers.re(r'(?P<name>[\w ]+) is (?P<health>failing|blocked) because of "(?P<reason>\w+)", since (?P<run>.+)'))
def the_source_is_unhealthy(world: World, name: str, health: str, reason: str, run: str) -> None:
    view = world.health()[name]
    assert (view.health, view.reason, view.last_run_results) == (health, reason, 0)
    assert view.checked_at == world.clock.now()
    assert view.since == {"this run": view.checked_at, "the run before": view.checked_at - timedelta(hours=3)}[run]
    assert view.last_healthy_results
    assert world.outcome(SOURCES[name]).health == health


@given(parsers.parse("a plan can use no offer of {name}"))
@then(parsers.parse("a plan can use no offer of {name}"))
def no_usable_offer(world: World, name: str) -> None:
    assert world.newest_snapshots(SOURCES[name])  # there are open listings, and all are left out
    assert world.usable_offers(SOURCES[name]) == []


@then(parsers.re(r"(?P<name>[\w ]+) is healthy and a plan can use (?P<count>\d) offers? of it"))
def healthy_with_offers(world: World, name: str, count: str) -> None:
    view = world.health()[name]
    assert (view.health, view.reason, view.detail, view.offers_are_stale) == ("healthy", None, None, False)
    assert view.checked_at == view.last_healthy_at == world.clock.now()
    assert world.outcome(SOURCES[name]).status == "completed"
    assert len(world.usable_offers(SOURCES[name])) == int(count)


@then(parsers.re(r"the snapshot of (?P<price>[\d.]+) is stored as (?P<mark>suspect|valid)"))
def the_snapshot_is_stored(world: World, price: str, mark: str) -> None:
    [snapshot] = world.newest_snapshots(TERABYTE)
    assert (snapshot.card_price, snapshot.suspect) == (Money.of(price), mark == "suspect")
    assert snapshot.seen_at == world.clock.now()


@then("the run reports 1 suspect snapshot")
def one_suspect(world: World) -> None:
    outcome = world.outcome(TERABYTE)
    assert (outcome.snapshots, outcome.suspect_snapshots, outcome.health) == (1, 1, "healthy")


@then('the Mercado Livre run fails as "human_check"')
def the_run_meets_a_check(world: World) -> None:
    outcome = world.outcome(MERCADO_LIVRE)
    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "human_check", 0)
    assert world.health()[MERCADO_LIVRE.name].detail == outcome.failure_detail
    assert MERCADO_LIVRE_SEARCH_URL in (outcome.failure_detail or "")


@then("only the search page of Mercado Livre was loaded, once")
def only_the_search_page_was_loaded(world: World) -> None:
    loads = [url for url in world.sites.loads if (urlsplit(url).hostname or "").endswith("mercadolivre.com.br")]
    assert loads == [MERCADO_LIVRE_SEARCH_URL]


@then("a plan can use the 2 offers of Mercado Livre until they are 24 h old")
def the_offers_last_a_day(world: World) -> None:
    assert len(world.usable_offers(MERCADO_LIVRE)) == 2
    assert len(world.usable_offers(MERCADO_LIVRE, after=timedelta(hours=21))) == 2  # seen 3 h before this run
    assert world.usable_offers(MERCADO_LIVRE, after=timedelta(hours=21, seconds=1)) == []


@then("the other three sources are healthy with 1 result each")
def the_others_are_healthy(world: World) -> None:
    others = [world.outcome(source) for source in (KABUM, PICHAU, TERABYTE)]
    assert [(outcome.status, outcome.snapshots, outcome.health) for outcome in others] == [
        ("completed", 1, "healthy")
    ] * 3


@then("the offers of Pichau were seen in this run")
def the_offers_are_new(world: World) -> None:
    assert {offer.seen_at for offer in world.usable_offers(PICHAU)} == {world.clock.now()}
