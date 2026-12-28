import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from cava.app.composition_root import build_collected_offer_catalog, build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.commands.tick_schedule import ScheduleTicked, TickSchedule
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.monitoring_run import MonitoringRun
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.inline_run_launcher import DeferredRunLauncher
from cava.core.monitoring.infrastructure.persistence.sqlite_monitoring_run_repository import (
    SqliteMonitoringRunRepository,
)
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.source_shipping import SourceShippingRate
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.monitoring_world import RecordingListener

scenarios("monitoring_schedule.feature")

SOURCES = {
    name: Source(SourceId(name.lower().replace(" ", "-")), name)
    for name in ("Kabum", "Pichau", "Terabyte", "Mercado Livre")
}
NAME_OF = {source.source_id.value: name for name, source in SOURCES.items()}
INSTANT = r"(?P<day>\d{4}-\d\d-\d\d) at (?P<time>\d\d:\d\d(?::\d\d)?)"
HISTORY_TABLES = ("monitoring_runs", "monitoring_run_sources", "monitoring_run_lists")


def ean13(prefix: str) -> str:
    digits = [int(digit) for digit in prefix]
    check = (10 - sum(digit * (3 if index % 2 else 1) for index, digit in enumerate(digits)) % 10) % 10
    return prefix + str(check)


def instant(day: str, clock_time: str) -> datetime:
    parts = [int(part) for part in clock_time.split(":")]
    year, month, date_of_month = (int(part) for part in day.split("-"))
    hour, minute, second = parts[0], parts[1], parts[2] if len(parts) > 2 else 0
    return datetime(year, month, date_of_month, hour, minute, second, tzinfo=BUSINESS_TIME_ZONE)


def mpn_of(name: str) -> str:
    return re.sub(r"\W", "-", name)


def search_text_of(name: str) -> str:
    return f"Marca {mpn_of(name)}"


def names_in(listing: str) -> list[str]:
    return [name.strip() for name in re.split(r",| and ", listing) if name.strip()]


def records_of(datatable: list[list[str]]) -> list[dict[str, str]]:
    header, *rows = datatable
    return [dict(zip(header, row, strict=True)) for row in rows]


class Connector(FakeSourceConnector):
    """A scripted source that can also fail on every read or crash."""

    def __init__(self) -> None:
        super().__init__()
        self.failure: ConnectorFailure | None = None
        self.crash: Exception | None = None

    def search(self, query: ProductQuery):  # type: ignore[no-untyped-def]
        if self.crash is not None:
            self.calls.append(query)
            raise self.crash
        if self.failure is not None:
            self.calls.append(query)
            return Err(self.failure)
        return super().search(query)

    def searched_texts(self) -> list[str]:
        return [call.text for call in self.calls if isinstance(call, ProductQuery)]


class OpenPurchaseLists:
    def __init__(self) -> None:
        self.ids: list[UUID] = []

    def product_ids(self) -> tuple[UUID, ...]:
        return tuple(self.ids)


@dataclass
class World:
    """Monitoring through the real mediator and a SQLite database; the sources, the clock and the threads are fakes."""

    database_file: Path
    clock: FakeClock = field(default_factory=lambda: FakeClock(datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))
    fakes: dict[str, Connector] = field(default_factory=lambda: {name: Connector() for name in SOURCES})
    rates: dict[str, SourceShippingRate] = field(
        default_factory=lambda: {name: SourceShippingRate(name, Money.zero()) for name in SOURCES}
    )
    products: dict[str, tuple[ProductId, str]] = field(default_factory=dict)
    purchase_lists: OpenPurchaseLists = field(default_factory=OpenPurchaseLists)
    listener: RecordingListener = field(default_factory=RecordingListener)
    ticked: ScheduleTicked | None = None
    saved_lists: dict[str, ShoppingList] = field(default_factory=dict)
    launcher: DeferredRunLauncher | None = None
    _open: tuple[Engine, Mediator] | None = None

    @property
    def engine(self) -> Engine:
        return self._opened()[0]

    @property
    def mediator(self) -> Mediator:
        return self._opened()[1]

    def _opened(self) -> tuple[Engine, Mediator]:
        """Opened on first use, so that a scenario can first say what shipping costs."""
        if self._open is None:
            engine = create_database_engine(self.database_file)
            upgrade_database(engine)
            repository = SqliteProductRepository(engine)
            for name, (product_id, ean) in self.products.items():
                identifiers = ProductIdentifiers.from_texts((ean,), "Marca", mpn=mpn_of(name))
                assert repository.add(Product(product_id, name, identifiers)) == Ok(None)
            self.launcher = DeferredRunLauncher(lambda run_id: self.mediator.send(ExecuteMonitoringRun(run_id)))
            mediator = build_mediator(
                engine=engine,
                clock=self.clock,
                offer_catalog=build_collected_offer_catalog(engine, SOURCES.values(), self.rates.values()),
                coupon_catalog=InMemoryCouponCatalog(),
                cashback_catalog=InMemoryCashbackCatalog(),
                source_connectors=InMemorySourceConnectors(
                    {source: self.fakes[name] for name, source in SOURCES.items()}
                ),
                run_launcher=self.launcher,
                run_listener=self.listener,
                open_purchase_lists=self.purchase_lists,
            )
            self._open = engine, mediator
        return self._open

    def close(self) -> None:
        if self._open is not None:
            self._open[0].dispose()
            self._open = None

    def history(self) -> tuple[MonitoringRunView, ...]:
        found = self.mediator.send(ListMonitoringRuns(limit=100))
        assert isinstance(found, Ok), found
        return found.value

    def latest(self) -> MonitoringRunView:
        return self.history()[0]

    def run_due(self, due_at: datetime) -> MonitoringRunView:
        [found] = [run for run in self.history() if run.due_at == due_at]
        return found

    def tick(self, at: datetime, *, starting: bool = False) -> None:
        self.clock.set(at)
        sent = self.mediator.send(TickSchedule(starting=starting))
        assert isinstance(sent, Ok), sent
        self.ticked = sent.value


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    world = World(tmp_path / "cava.db")
    yield world
    world.close()


def observed(world: World, row: dict[str, str], seen_at: datetime) -> ObservedListing:
    source = SOURCES[row["source"]]
    ean = world.products[row["shows"]][1]
    return ObservedListing(
        source_id=source.source_id,
        external_id=ean,
        seller=Seller(source.source_id.value, f"{source.name}!"),
        url=f"https://{source.source_id.value}.example/{ean}",
        title=row["shows"],
        condition=Condition.NEW,
        card_price=Money.of(row["card"]),
        pix_price=None,
        stock=None,
        seen_at=seen_at,
        identifiers=ListingIdentifiers(gtin=ean, brand="Marca", mpn=mpn_of(row["shows"])),
    )


def script_sources(world: World, rows: list[dict[str, str]], seen_at: datetime) -> None:
    shown: dict[tuple[str, str], list[ObservedListing]] = {}
    for row in rows:
        shown.setdefault((row["source"], row["shows"]), []).append(observed(world, row, seen_at))
    for (source, name), observations in shown.items():
        world.fakes[source].answer_search(search_text_of(name), Ok(tuple(observations)))


@given(parsers.parse('the products "{names}"'))
def products(world: World, names: str) -> None:
    for index, name in enumerate(names.split(", ")):
        world.products[name] = (ProductId.new(), ean13(f"40063813{index:04d}"))


@given(parsers.re(r'"(?P<name>[^"]+)" is watched$'))
def is_watched(world: World, name: str) -> None:
    SqliteWatchedProductRepository(world.engine).watch(
        WatchedProduct(world.products[name][0].value, datetime(2026, 12, 1, 8, 0, tzinfo=BUSINESS_TIME_ZONE))
    )


@given(parsers.re(r'"(?P<name>[^"]+)" is on an open purchase list$'))
def is_on_a_purchase_list(world: World, name: str) -> None:
    world.purchase_lists.ids.append(world.products[name][0].value)


@given(parsers.re(r'a saved list "(?P<name>[^"]+)" asks for "(?P<wanted>[^"]+)"$'))
def a_saved_list(world: World, name: str, wanted: str) -> None:
    drafts = [LineDraft(each, 1, (str(world.products[each][0].value),), False, ()) for each in names_in(wanted)]
    created_at = datetime(2026, 12, 26, 10, 0, tzinfo=BUSINESS_TIME_ZONE) + timedelta(minutes=len(world.saved_lists))
    created = ShoppingList.create(ShoppingListId.new(), name, PlanningMode.PURCHASE, drafts, created_at)
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(world.engine).add(created.value)
    world.saved_lists[name] = created.value


@given(parsers.parse("{source} has no shipping rate"))
def no_shipping_rate(world: World, source: str) -> None:
    del world.rates[source]


@given(parsers.re(rf"the last completed run began on {INSTANT}$"))
def the_last_completed_run(world: World, day: str, time: str) -> None:
    began = instant(day, time)
    run = MonitoringRun.due(Trigger.SCHEDULED, began).started(began)
    runs = SqliteMonitoringRunRepository(world.engine)
    runs.add(run)
    runs.save(run.finish(began + timedelta(minutes=1)))


@given(parsers.re(rf"a run due on {INSTANT} was left running$"))
def a_run_was_left_running(world: World, day: str, time: str) -> None:
    due = instant(day, time)
    SqliteMonitoringRunRepository(world.engine).add(MonitoringRun.due(Trigger.SCHEDULED, due).started(due))


@given(parsers.re(rf"on {INSTANT} the sources will show$"))
def the_sources_will_show(world: World, day: str, time: str, datatable: list[list[str]]) -> None:
    script_sources(world, records_of(datatable), instant(day, time))


@given(parsers.re(rf"the sources were collected on {INSTANT} and show$"))
def the_sources_were_collected(world: World, day: str, time: str, datatable: list[list[str]]) -> None:
    rows = records_of(datatable)
    script_sources(world, rows, instant(day, time))
    world.clock.set(instant(day, time))
    collected = world.mediator.send(CollectOffers(tuple(search_text_of(row["shows"]) for row in rows)))
    assert isinstance(collected, Ok)
    assert {run.status for run in collected.value.runs if run.snapshots} == {"completed"}
    assert isinstance(world.mediator.send(IdentifyProduct()), Ok)


@given(parsers.re(r"(?P<source>\w+(?: \w+)?) times out$"))
def a_source_times_out(world: World, source: str) -> None:
    world.fakes[source].failure = ConnectorFailure(FailureKind.TIMEOUT, "the page took too long")


@given(parsers.re(r"(?P<sources>[\w ,]+) time out$"))
def sources_time_out(world: World, sources: str) -> None:
    for source in names_in(sources):
        world.fakes[source].failure = ConnectorFailure(FailureKind.TIMEOUT, "the page took too long")


@given(parsers.re(r"(?P<source>\w+(?: \w+)?) crashes$"))
def a_source_crashes(world: World, source: str) -> None:
    world.fakes[source].crash = RuntimeError("the browser died")


@when(parsers.re(rf"the schedule ticks on {INSTANT}$"))
def the_schedule_ticks(world: World, day: str, time: str) -> None:
    world.tick(instant(day, time))


@when(parsers.re(rf"the app starts on {INSTANT}$"))
def the_app_starts(world: World, day: str, time: str) -> None:
    world.tick(instant(day, time), starting=True)


@when(parsers.re(rf"someone asks for a run now on {INSTANT}$"))
def a_run_now(world: World, day: str, time: str) -> None:
    world.clock.set(instant(day, time))
    assert isinstance(world.mediator.send(RunMonitoringNow()), Ok)


@when("the run in progress finishes")
def the_run_finishes(world: World) -> None:
    assert world.launcher is not None
    world.launcher.run_all()


@then(parsers.re(r'exactly 1 run started, triggered as "(?P<trigger>\w+)"(?: and due on ' + INSTANT + r")?$"))
def exactly_one_run_started(world: World, trigger: str, day: str | None, time: str | None) -> None:
    assert world.ticked is not None
    assert world.ticked.run is not None
    assert (world.ticked.run.status, world.ticked.run.trigger) == ("running", trigger)
    assert world.launcher is not None
    assert world.launcher.pending == [world.ticked.run.run_id]
    if day is not None and time is not None:
        assert world.ticked.run.due_at == instant(day, time)


@then("no run started")
def no_run_started(world: World) -> None:
    assert world.ticked is not None
    assert world.ticked.run is None
    assert world.launcher is not None
    assert world.launcher.pending == []


@then(parsers.re(r"the history has (?P<count>\d+) runs?$"))
def the_history_has(world: World, count: str) -> None:
    assert len(world.history()) == int(count)


@then(parsers.re(rf'the latest run is "(?P<status>\w+)", triggered as "(?P<trigger>\w+)" and due on {INSTANT}$'))
def the_latest_run_is(world: World, status: str, trigger: str, day: str, time: str) -> None:
    latest = world.latest()
    assert (latest.status, latest.trigger, latest.due_at) == (status, trigger, instant(day, time))
    if status != "skipped":
        assert latest.started_at is not None
        assert latest.finished_at is not None


@then(
    parsers.re(
        rf'the latest run is "skipped" because of "(?P<reason>\w+)", due on {INSTANT}, with no start and no results$'
    )
)
def the_latest_run_is_skipped(world: World, reason: str, day: str, time: str) -> None:
    latest = world.latest()
    assert (latest.status, latest.skip_reason, latest.due_at) == ("skipped", reason, instant(day, time))
    assert (latest.started_at, latest.finished_at, latest.sources, latest.lists) == (None, None, (), ())


@then(parsers.re(r'the latest run was triggered as "(?P<trigger>\w+)"$'))
def the_latest_run_was_triggered_as(world: World, trigger: str) -> None:
    assert world.latest().trigger == trigger


@then("the latest run has these source results")
def the_source_results(world: World, datatable: list[list[str]]) -> None:
    shown = [
        {
            "source": NAME_OF[each.source],
            "status": each.status,
            "failure": each.failure_kind or "",
            "snapshots": str(each.snapshots),
        }
        for each in world.latest().sources
    ]
    assert sorted(shown, key=lambda row: row["source"]) == sorted(records_of(datatable), key=lambda row: row["source"])
    assert len(shown) == len(SOURCES)


@then(parsers.re(r'the source "(?P<source>[\w ]+)" of the latest run failed with "(?P<kind>\w+)"$'))
def the_source_failed(world: World, source: str, kind: str) -> None:
    [found] = [each for each in world.latest().sources if NAME_OF[each.source] == source]
    assert (found.status, found.failure_kind) == ("failed", kind)
    assert "the browser died" not in (found.failure_detail or "")


@then(parsers.re(r'the source "(?P<source>[\w ]+)" of the latest run completed with (?P<count>\d+) snapshots?$'))
def the_source_completed(world: World, source: str, count: str) -> None:
    [found] = [each for each in world.latest().sources if NAME_OF[each.source] == source]
    assert (found.status, found.snapshots) == ("completed", int(count))


@then(parsers.re(r"the latest run has (?P<count>\d+) failed source results$"))
def the_failed_source_results(world: World, count: str) -> None:
    sources = world.latest().sources
    assert [each.status for each in sources] == ["failed"] * int(count)
    assert {each.failure_kind for each in sources} == {"timeout"}


@then("the latest run has no source results")
def no_source_results(world: World) -> None:
    assert world.latest().sources == ()


@then("the offers of Kabum, Pichau and Mercado Livre are stored, and Terabyte has none")
def the_offers_are_stored(world: World) -> None:
    listings = SqliteListingRepository(world.engine)
    for name in ("Kabum", "Pichau", "Mercado Livre"):
        [listing] = listings.open_listings_of(SOURCES[name].source_id)
        assert len(listings.snapshots_of(listing.listing_id)) == 1
    assert listings.open_listings_of(SOURCES["Terabyte"].source_id) == ()


@then(parsers.re(rf'the run due on {INSTANT} is still "(?P<status>\w+)"$'))
def the_run_is_still(world: World, day: str, time: str, status: str) -> None:
    assert world.run_due(instant(day, time)).status == status


@then(parsers.re(rf'the run due on {INSTANT} is "(?P<status>\w+)"$'))
def the_run_is(world: World, day: str, time: str, status: str) -> None:
    assert world.run_due(instant(day, time)).status == status


@then(parsers.re(rf'the run due on {INSTANT} is "failed" with the failure "(?P<kind>\w+)"$'))
def the_run_failed_with(world: World, day: str, time: str, kind: str) -> None:
    run = world.run_due(instant(day, time))
    assert (run.status, run.failure_kind) == ("failed", kind)
    assert run.finished_at is not None


@then("no list was re-optimized")
def no_list_was_reoptimized(world: World) -> None:
    assert world.latest().lists == ()
    plans = world.mediator.send(ListPlans())
    assert plans == Ok(())


@then("the lists of the latest run are")
def the_list_results(world: World, datatable: list[list[str]]) -> None:
    shown = [
        {"list": each.name, "outcome": each.outcome, "failure": each.failure_kind or ""}
        for each in world.latest().lists
    ]
    assert shown == records_of(datatable)


@then(parsers.re(r'the new plan of "(?P<name>[^"]+)" buys "(?P<item>[^"]+)" at (?P<price>[\d.]+)$'))
def the_new_plan_buys(world: World, name: str, item: str, price: str) -> None:
    [result] = [each for each in world.latest().lists if each.name == name]
    assert result.buy_plan_id is not None
    plan = world.mediator.send(GetPlan(result.buy_plan_id))
    assert isinstance(plan, Ok)
    bought = [(each.line_label, each.unit_price) for order in plan.value.source_orders for each in order.items]
    assert bought == [(item, Money.of(price))]
    assert (result.is_complete, result.real_total) == (True, Money.of(price))


@then(parsers.re(r'the saved lists are unchanged and "(?P<name>[^"]+)" has (?P<count>\d+) plans?$'))
def the_lists_are_unchanged(world: World, name: str, count: str) -> None:
    repository = SqliteShoppingListRepository(world.engine)
    for saved in world.saved_lists.values():
        assert repository.get(saved.shopping_list_id) == saved
    assert len(repository.list_all()) == len(world.saved_lists)
    plans = world.mediator.send(ListPlans())
    assert isinstance(plans, Ok)
    own = world.saved_lists[name].shopping_list_id.value
    assert len([plan for plan in plans.value if plan.shopping_list_id == own]) == int(count)


@then(parsers.re(r'every source was searched exactly once for "(?P<names>[^"]+)"$'))
def every_source_searched_once(world: World, names: str) -> None:
    expected = sorted(search_text_of(name) for name in names_in(names))
    for fake in world.fakes.values():
        assert sorted(fake.searched_texts()) == expected


@then(parsers.re(r'no source was searched for "(?P<name>[^"]+)"$'))
def no_source_searched_for(world: World, name: str) -> None:
    for fake in world.fakes.values():
        assert search_text_of(name) not in fake.searched_texts()


@then("no source was searched")
def no_source_searched(world: World) -> None:
    assert [fake.searched_texts() for fake in world.fakes.values()] == [[]] * len(SOURCES)


@then("the database refuses to delete from every monitoring history table")
def the_database_refuses_to_delete(world: World) -> None:
    for table in HISTORY_TABLES:
        with world.engine.connect() as connection:
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() >= 1
        with pytest.raises(DBAPIError, match="never deleted"), world.engine.begin() as connection:
            connection.execute(text(f"DELETE FROM {table}"))


@then(parsers.re(rf"the database refuses to change the finished run due on {INSTANT}$"))
def the_database_refuses_to_change(world: World, day: str, time: str) -> None:
    run = world.run_due(instant(day, time))
    with pytest.raises(DBAPIError, match="never changes"), world.engine.begin() as connection:
        connection.execute(
            text("UPDATE monitoring_runs SET status = 'running' WHERE id = :id"), {"id": str(run.run_id)}
        )


@then(parsers.re(r"the history lists (?P<count>\d+) runs, the skipped one included, newest first$"))
def the_history_lists(world: World, count: str) -> None:
    history = world.history()
    assert len(history) == int(count)
    assert [run.status for run in history] == ["skipped", "completed", "completed"]
    assert [run.due_at for run in history] == sorted((run.due_at for run in history), reverse=True)
