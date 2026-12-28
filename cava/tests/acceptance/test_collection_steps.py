from collections.abc import Iterator
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers, OffersCollected, SourceRunOutcome
from cava.core.collection.domain.collection_run import CollectionRunId, RunStatus
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer, ScriptSession
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("collection.feature")

SOURCES = {name: Source(SourceId(name.lower()), name) for name in ("Kabum", "Terabyte", "Pichau")}
TODAY = datetime(2026, 12, 27, 0, 0, tzinfo=BUSINESS_TIME_ZONE)
RYZEN = "Ryzen 5 7600"
PAGE_TEXT = "Review by Maria Souza"
PRICES = r"card R\$ (?P<card>[\d,.]+) and PIX R\$ (?P<pix>[\d,.]+)"


def money(text: str) -> Money:
    return Money.of(text.replace(",", ""))


def at(clock_time: str) -> datetime:
    hour, minute = clock_time.split(":")
    return TODAY.replace(hour=int(hour), minute=int(minute))


def key_of(source: str, title: str = RYZEN) -> ListingKey:
    source_id = SOURCES[source].source_id
    return ListingKey(source_id, source_id.value, title)


@dataclass
class World:
    """`CollectOffers` through the real mediator and database, over scripted connectors."""

    engine: Engine
    clock: FakeClock
    fakes: dict[str, FakeSourceConnector]
    mediator: Mediator
    listing_key: ListingKey = field(default_factory=lambda: key_of("Kabum"))
    earlier_snapshots: tuple[PriceSnapshot, ...] = ()
    outcomes: dict[str, SourceRunOutcome] = field(default_factory=dict)

    def seen(self, source: str, title: str = RYZEN, card: str = "1099.90", pix: str = "989.91") -> ObservedListing:
        source_id = SOURCES[source].source_id
        return ObservedListing(
            source_id=source_id,
            external_id=title,
            seller=Seller(source_id.value, source),
            url=f"https://{source_id.value}.example/{title.replace(' ', '-')}",
            title=title,
            condition=Condition.NEW,
            card_price=money(card),
            pix_price=money(pix),
            stock=None,
            seen_at=self.clock.now(),
        )

    def collect(self, *searches: str, source: str | None = None) -> None:
        sources = () if source is None else (SOURCES[source].source_id.value,)
        result = self.mediator.send(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        assert isinstance(result.value, OffersCollected)
        self.outcomes = {outcome.source: outcome for outcome in result.value.runs}

    def listing(self, listing_key: ListingKey) -> Listing:
        listing = SqliteListingRepository(self.engine).find(listing_key)
        assert listing is not None
        return listing

    def snapshots(self, listing_key: ListingKey) -> tuple[PriceSnapshot, ...]:
        return SqliteListingRepository(self.engine).snapshots_of(self.listing(listing_key).listing_id)

    def snapshot_at(self, clock_time: str) -> PriceSnapshot:
        [snapshot] = [taken for taken in self.snapshots(self.listing_key) if taken.seen_at == at(clock_time)]
        return snapshot


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    clock = FakeClock(at("08:00"))
    fakes = {name: FakeSourceConnector() for name in SOURCES}
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({SOURCES[name]: fake for name, fake in fakes.items()}),
    )
    yield World(engine, clock, fakes, mediator)
    engine.dispose()


@given(parsers.re(r'"Kabum / Ryzen 5 7600" was seen at (?P<time>\d\d:\d\d) with ' + PRICES))
def seen_in_an_earlier_run(world: World, time: str, card: str, pix: str) -> None:
    world.clock.set(at(time))
    world.fakes["Kabum"].answer_search(RYZEN, Ok((world.seen("Kabum", card=card, pix=pix),)))
    world.collect(RYZEN, source="Kabum")


@when(parsers.re(r"the (?P<time>\d\d:\d\d) run sees " + PRICES))
def the_run_sees(world: World, time: str, card: str, pix: str) -> None:
    world.clock.set(at(time))
    world.fakes["Kabum"].answer_refresh(world.listing_key, Ok(world.seen("Kabum", card=card, pix=pix)))
    world.collect(source="Kabum")


@when(parsers.re(r"the (?P<time>\d\d:\d\d) run finds it out of stock (?P<price>with a price|without a price)"))
def the_run_finds_it_out_of_stock(world: World, time: str, price: str) -> None:
    world.clock.set(at(time))
    page = replace(world.seen("Kabum"), stock=0)
    if price == "without a price":
        page = replace(page, card_price=None, pix_price=None)
    world.fakes["Kabum"].answer_refresh(world.listing_key, Ok(page))
    world.collect(source="Kabum")


@then(parsers.parse('"Kabum / Ryzen 5 7600" has {count:d} snapshots'))
def it_has_snapshots(world: World, count: int) -> None:
    assert len(world.snapshots(world.listing_key)) == count


@then(parsers.re(r"its (?P<time>\d\d:\d\d) snapshot still has " + PRICES))
def its_snapshot_has_prices(world: World, time: str, card: str, pix: str) -> None:
    snapshot = world.snapshot_at(time)
    assert (snapshot.card_price, snapshot.pix_price) == (money(card), money(pix))


@then(parsers.re(r"its (?P<time>\d\d:\d\d) snapshot has stock 0"))
def its_snapshot_is_out_of_stock(world: World, time: str) -> None:
    assert world.snapshot_at(time).stock == 0


@then("every snapshot is in Sao Paulo time, names its run and is not suspect")
def every_snapshot_is_complete(world: World) -> None:
    snapshots = world.snapshots(world.listing_key)
    runs = SqliteCollectionRunRepository(world.engine)
    assert len({snapshot.run_id for snapshot in snapshots}) == len(snapshots)
    assert all(runs.get(snapshot.run_id) is not None for snapshot in snapshots)
    assert all(snapshot.seen_at.tzinfo is BUSINESS_TIME_ZONE for snapshot in snapshots)
    assert not any(snapshot.suspect for snapshot in snapshots)


@given('"Terabyte / Ryzen 5 7600" is open with 37 snapshots')
def terabyte_has_37_snapshots(world: World) -> None:
    world.listing_key = key_of("Terabyte")
    for day in range(37, 0, -1):
        world.clock.set(at("08:00") - timedelta(days=day))
        world.fakes["Terabyte"].answer_search(RYZEN, Ok((world.seen("Terabyte"),)))
        world.collect(RYZEN, source="Terabyte")
    world.earlier_snapshots = world.snapshots(world.listing_key)
    assert len(world.earlier_snapshots) == 37
    assert world.listing(world.listing_key).is_open


@given("a run finds its page gone")
@when("a run finds its page gone")
def a_run_finds_the_page_gone(world: World) -> None:
    world.clock.set(at("08:00"))
    world.fakes["Terabyte"].answer_refresh(world.listing_key, Ok(ListingGone()))
    world.collect(source="Terabyte")
    assert world.outcomes["terabyte"].closed_listings == 1


@given("a run without searches does not read it again")
def a_closed_listing_is_not_refreshed(world: World) -> None:
    calls_before = len(world.fakes["Terabyte"].calls)
    world.collect(source="Terabyte")
    assert len(world.fakes["Terabyte"].calls) == calls_before


@when("a search finds it again")
def a_search_finds_it_again(world: World) -> None:
    world.clock.set(at("11:00"))
    world.fakes["Terabyte"].answer_search(RYZEN, Ok((world.seen("Terabyte"),)))
    world.collect(RYZEN, source="Terabyte")


@then(parsers.re(r'"(?P<source>Kabum|Terabyte) / Ryzen 5 7600" is (?P<state>open|closed)'))
def the_listing_is(world: World, source: str, state: str) -> None:
    assert world.listing(key_of(source)).is_open is (state == "open")


@then("its 37 snapshots are unchanged")
def its_snapshots_are_unchanged(world: World) -> None:
    assert world.snapshots(world.listing_key) == world.earlier_snapshots


@then("it has its 37 old snapshots and a new one")
def it_has_its_history_and_a_new_snapshot(world: World) -> None:
    *old, new = world.snapshots(world.listing_key)
    assert tuple(old) == world.earlier_snapshots
    assert new.seen_at == at("11:00")


@given(parsers.parse('the sources Kabum, Terabyte and Pichau each sell "{title}"'))
def every_source_sells(world: World, title: str) -> None:
    for name, fake in world.fakes.items():
        fake.answer_search(title, Ok((world.seen(name, title),)))


@given("the Terabyte connector raises a timeout")
def terabyte_raises_a_timeout(world: World) -> None:
    world.fakes["Terabyte"].answer_search(RYZEN, TimeoutError(f"no price in <p>{PAGE_TEXT}</p>"))


@when("the offers are collected")
def the_offers_are_collected(world: World) -> None:
    world.clock.set(at("11:00"))
    world.collect(RYZEN)


@then("the command succeeds")
def the_command_succeeds(world: World) -> None:
    assert list(world.outcomes) == ["kabum", "terabyte", "pichau"]


@then("the runs of Kabum and Pichau complete with 1 snapshot each")
def the_other_runs_complete(world: World) -> None:
    for source in ("kabum", "pichau"):
        assert (world.outcomes[source].status, world.outcomes[source].snapshots) == ("completed", 1)


@then("the run of Terabyte is stored as failed with its error and finish time")
def the_terabyte_run_failed(world: World) -> None:
    outcome = world.outcomes["terabyte"]
    run = SqliteCollectionRunRepository(world.engine).get(CollectionRunId(outcome.run_id))
    assert outcome.status == "failed"
    assert run is not None
    assert run.status is RunStatus.FAILED
    detail = f'TimeoutError while searching terabyte for "{RYZEN}"'
    assert run.failure == ConnectorFailure(FailureKind.UNEXPECTED, detail)
    assert run.finished_at == at("11:00")


@then("the text of the page quoted by the error is not in the database")
def the_page_text_is_not_stored(world: World) -> None:
    with closing(world.engine.raw_connection()) as connection:
        dump = "\n".join(connection.driver_connection.iterdump())  # type: ignore[union-attr]
    assert "TimeoutError while searching terabyte" in dump
    assert PAGE_TEXT not in dump


@given('Kabum has the open listings "A", "B" and "C"')
def kabum_has_open_listings(world: World) -> None:
    world.fakes["Kabum"].answer_search("parts", Ok(tuple(world.seen("Kabum", title) for title in "ABC")))
    world.collect("parts", source="Kabum")
    world.clock.set(at("11:00"))
    for title in "ABC":
        world.fakes["Kabum"].answer_refresh(key_of("Kabum", title), Ok(world.seen("Kabum", title)))


@given('the page of "B" times out')
def the_page_of_b_times_out(world: World) -> None:
    failure = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
    world.fakes["Kabum"].answer_refresh(key_of("Kabum", "B"), Err(failure))


@then("the run of Kabum completes with 1 failed read and 2 snapshots")
def the_kabum_run_completes(world: World) -> None:
    outcome = world.outcomes["kabum"]
    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", 1, 2)


@then('"A" and "C" have a new snapshot and "B" does not')
def only_a_and_c_have_a_new_snapshot(world: World) -> None:
    assert [len(world.snapshots(key_of("Kabum", title))) for title in "ABC"] == [2, 1, 2]


class TimedLoader:
    """Every request takes 2 s of fake time."""

    user_agent = "Chrome"

    def __init__(self) -> None:
        self.now = 0.0
        self.loads: list[tuple[float, float]] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def load(self, url: str, wait_for: str | None) -> Result[LoadedPage, ConnectorFailure]:
        self._take_time()
        return Ok(LoadedPage(url, url, 200, "", TODAY))

    def fetch_robots(self, robots_url: str) -> Result[RobotsAnswer, ConnectorFailure]:
        self._take_time()
        return Ok(RobotsAnswer(404, ""))

    def open_script_session(self) -> AbstractContextManager[ScriptSession]:
        raise AssertionError("this test runs no calculator script")

    def _take_time(self) -> None:
        self.loads.append((self.now, self.now + 2))
        self.now += 2


@given("5 pages of one source", target_fixture="pages")
def five_pages() -> list[str]:
    return [f"https://kabum.example/{number}" for number in range(5)]


@when("they are read politely", target_fixture="loader")
def read_politely(pages: list[str]) -> TimedLoader:
    loader = TimedLoader()
    reader = PolitePageReader(loader, PagePacer(monotonic=loader.monotonic, sleep=loader.sleep))
    assert all(isinstance(reader.read(page), Ok) for page in pages)
    return loader


@then("no two loads are less than 3 seconds apart")
def loads_are_apart(loader: TimedLoader) -> None:
    assert len(loader.loads) == 6  # robots.txt and the 5 pages
    assert all(later[0] - earlier[1] >= 3 for earlier, later in zip(loader.loads, loader.loads[1:], strict=False))
