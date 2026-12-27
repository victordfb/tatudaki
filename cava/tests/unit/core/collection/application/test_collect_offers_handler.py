import logging
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from cava.core.collection.application.commands.collect_offers import (
    CollectOffers,
    InvalidCollectionRequest,
    OffersCollected,
    SourceRunOutcome,
)
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId, RunStatus
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceConnectors,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM = Source(SourceId("kabum"), "Kabum")
PICHAU = Source(SourceId("pichau"), "Pichau")
TERABYTE = Source(SourceId("terabyte"), "Terabyte")
EIGHT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
ELEVEN = datetime(2026, 12, 27, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")


def seen(
    external_id: str,
    price: str = "100.00",
    *,
    source: Source = KABUM,
    seller: str | None = None,
    stock: int | None = None,
    at: datetime = EIGHT,
) -> ObservedListing:
    return ObservedListing(
        source_id=source.source_id,
        external_id=external_id,
        seller=Seller(seller or source.source_id.value, seller or source.name),
        url=f"https://{source.source_id.value}.example/{external_id}",
        title=external_id,
        condition=Condition.NEW,
        card_price=Money.of(price),
        pix_price=None,
        stock=stock,
        seen_at=at,
    )


def key(external_id: str, source: Source = KABUM, seller: str | None = None) -> ListingKey:
    return ListingKey(source.source_id, seller or source.source_id.value, external_id)


class Collection:
    """The handler over in-memory adapters, one fake connector per source."""

    def __init__(
        self,
        *sources: Source,
        open_errors: Mapping[SourceId, Exception] | None = None,
        close_errors: Mapping[SourceId, Exception] | None = None,
        listings: InMemoryListingRepository | None = None,
        runs: InMemoryCollectionRunRepository | None = None,
    ) -> None:
        self.clock = FakeClock(EIGHT)
        self.fakes = {source: FakeSourceConnector() for source in sources}
        self.connectors = InMemorySourceConnectors(self.fakes, open_errors, close_errors)
        self.listings = listings or InMemoryListingRepository()
        self.runs = runs or InMemoryCollectionRunRepository()
        self.handler = CollectOffersHandler(self.connectors, self.listings, self.runs, self.clock)

    def collect(self, *searches: str, sources: tuple[str, ...] = ()) -> tuple[SourceRunOutcome, ...]:
        result = self.handler.handle(CollectOffers(searches, sources))
        assert isinstance(result, Ok)
        return result.value.runs

    def collect_one(self, *searches: str) -> SourceRunOutcome:
        [outcome] = self.collect(*searches)
        return outcome

    def store(self, *observations: ObservedListing) -> None:
        """Listings already known from an earlier run."""
        for observation in observations:
            run = CollectionRun.start(observation.source_id, EIGHT)
            listing = Listing.first_seen(observation)
            self.listings.record(listing, PriceSnapshot.of(observation, listing.listing_id, run.run_id))

    def listing(self, listing_key: ListingKey) -> Listing:
        listing = self.listings.find(listing_key)
        assert listing is not None
        return listing

    def prices(self, listing_key: ListingKey) -> list[str]:
        snapshots = self.listings.snapshots_of(self.listing(listing_key).listing_id)
        return [str(snapshot.card_price.amount) for snapshot in snapshots if snapshot.card_price is not None]

    def run_of(self, outcome: SourceRunOutcome) -> CollectionRun:
        run = self.runs.get(CollectionRunId(outcome.run_id))
        assert run is not None
        return run


def test_without_registered_sources_nothing_runs() -> None:
    assert Collection().handler.handle(CollectOffers(("ryzen",))) == Ok(OffersCollected(()))


def test_without_sources_every_registered_source_runs_in_registration_order() -> None:
    collection = Collection(TERABYTE, KABUM, PICHAU)

    outcomes = collection.collect("ryzen")

    assert [outcome.source for outcome in outcomes] == ["terabyte", "kabum", "pichau"]
    assert collection.connectors.opened == [TERABYTE.source_id, KABUM.source_id, PICHAU.source_id]


def test_with_sources_only_those_run() -> None:
    collection = Collection(TERABYTE, KABUM, PICHAU)

    outcomes = collection.collect("ryzen", sources=("pichau", "terabyte"))

    assert {outcome.source for outcome in outcomes} == {"pichau", "terabyte"}
    assert collection.fakes[KABUM].calls == []


def test_an_invalid_request_lists_every_problem_and_runs_nothing() -> None:
    collection = Collection(KABUM)

    result = collection.handler.handle(CollectOffers(("ryzen", " ", ""), ("kabum", "amazon", "kabum")))

    assert isinstance(result, Err)
    problems = result.error.problems
    assert isinstance(result.error, InvalidCollectionRequest)
    assert len(problems) == 4
    assert [problem for problem in problems if "blank" in problem] == [
        "search 2: the text is blank",
        "search 3: the text is blank",
    ]
    assert "unknown source amazon" in problems
    assert "source kabum is listed twice" in problems
    assert all(problem in result.error.message for problem in problems)
    assert collection.connectors.opened == []


def test_a_run_without_searches_or_open_listings_completes_empty() -> None:
    outcome = Collection(KABUM).collect_one()

    assert (outcome.status, outcome.snapshots, outcome.closed_listings, outcome.failed_reads) == ("completed", 0, 0, 0)
    assert (outcome.failure_kind, outcome.failure_detail) == (None, None)


def test_a_search_without_results_is_a_successful_read() -> None:
    collection = Collection(KABUM)

    outcome = collection.collect_one("ryzen")

    assert (outcome.status, outcome.failed_reads) == ("completed", 0)
    assert collection.fakes[KABUM].calls == [ProductQuery("ryzen")]


def test_searches_come_first_and_new_listings_are_not_read_again() -> None:
    collection = Collection(KABUM)
    collection.store(seen("old"))
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("new"),)))
    collection.fakes[KABUM].answer_refresh(key("old"), Ok(seen("old")))

    outcome = collection.collect_one("ryzen", "b650")

    assert collection.fakes[KABUM].calls == [ProductQuery("ryzen"), ProductQuery("b650"), key("old")]
    assert outcome.snapshots == 2


def test_a_listing_found_by_a_search_is_not_refreshed_in_the_same_run() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"))
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5", "90.00", at=ELEVEN),)))

    outcome = collection.collect_one("ryzen")

    assert (outcome.status, outcome.snapshots) == ("completed", 1)
    assert collection.fakes[KABUM].calls == [ProductQuery("ryzen")]


def test_the_same_prices_seen_again_still_give_a_new_snapshot() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))
    first = collection.collect_one("ryzen")
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5", at=ELEVEN),)))
    second = collection.collect_one("ryzen")

    snapshots = collection.listings.snapshots_of(collection.listing(key("r5")).listing_id)

    assert [snapshot.seen_at for snapshot in snapshots] == [EIGHT, ELEVEN]
    assert [snapshot.run_id.value for snapshot in snapshots] == [first.run_id, second.run_id]
    assert snapshots[0].card_price == snapshots[1].card_price


def test_the_first_observation_of_a_listing_in_a_run_wins() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5", "100.00"), seen("r5", "90.00"))))
    collection.fakes[KABUM].answer_search("7600", Ok((seen("r5", "80.00"),)))

    outcome = collection.collect_one("ryzen", "7600")

    assert outcome.snapshots == 1
    assert collection.prices(key("r5")) == ["100.00"]


def test_the_same_page_at_two_sellers_is_two_listings() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5", "100.00"), seen("r5", "90.00", seller="other"))))

    assert collection.collect_one("ryzen").snapshots == 2
    assert collection.prices(key("r5", seller="other")) == ["90.00"]


def test_a_listing_missing_from_the_search_results_stays_open_and_is_refreshed() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(seen("r5", "95.00", at=ELEVEN)))

    outcome = collection.collect_one("ryzen")

    assert (outcome.snapshots, outcome.closed_listings) == (1, 0)
    assert collection.listing(key("r5")).is_open
    assert collection.prices(key("r5")) == ["100.00", "95.00"]


def test_only_the_open_listings_of_the_source_are_refreshed() -> None:
    collection = Collection(KABUM, PICHAU)
    collection.store(seen("closed"), seen("open"), seen("elsewhere", source=PICHAU))
    collection.listings.save(collection.listing(key("closed")).closed(EIGHT))
    collection.fakes[KABUM].answer_refresh(key("open"), Ok(seen("open")))

    [outcome] = collection.collect(sources=("kabum",))

    assert outcome.status == "completed"
    assert collection.fakes[KABUM].calls == [key("open")]


def test_a_gone_page_closes_the_listing_without_a_snapshot() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(ListingGone()))
    collection.clock.set(ELEVEN)

    outcome = collection.collect_one()

    assert (outcome.status, outcome.snapshots, outcome.closed_listings) == ("completed", 0, 1)
    assert collection.listing(key("r5")).closed_at == ELEVEN
    assert collection.prices(key("r5")) == ["100.00"]


def test_an_out_of_stock_page_gives_a_snapshot_and_keeps_the_listing_open() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"), seen("b650"))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(seen("r5", "95.00", stock=0, at=ELEVEN)))
    without_price = replace(seen("b650", stock=0, at=ELEVEN), card_price=None)
    collection.fakes[KABUM].answer_refresh(key("b650"), Ok(without_price))

    assert collection.collect_one().snapshots == 2

    for external_id, card_price in (("r5", Money.of("95.00")), ("b650", None)):
        listing = collection.listing(key(external_id))
        latest = collection.listings.snapshots_of(listing.listing_id)[-1]
        assert listing.is_open
        assert (latest.stock, latest.card_price) == (0, card_price)


def test_a_page_with_another_seller_closes_the_old_listing_and_prices_the_new_one() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", seller="old"))
    collection.fakes[KABUM].answer_refresh(key("r5", seller="old"), Ok(seen("r5", "80.00", seller="new", at=ELEVEN)))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.snapshots, outcome.closed_listings) == ("completed", 1, 1)
    assert not collection.listing(key("r5", seller="old")).is_open
    assert collection.prices(key("r5", seller="old")) == ["100.00"]
    assert collection.listing(key("r5", seller="new")).is_open
    assert collection.prices(key("r5", seller="new")) == ["80.00"]


@pytest.mark.parametrize("answer", [seen("other"), seen("r5", source=PICHAU)])
def test_a_refresh_answering_for_another_listing_is_an_unreadable_read(answer: ObservedListing) -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(answer))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.failure_kind, outcome.failed_reads) == ("failed", "unreadable", 1)
    assert collection.listing(key("r5")).is_open
    assert collection.prices(key("r5")) == ["100.00"]


def test_a_search_result_of_another_source_is_an_unreadable_read_and_stores_nothing() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"), seen("r5", source=PICHAU))))

    outcome = collection.collect_one("ryzen")

    assert (outcome.status, outcome.failure_kind, outcome.snapshots) == ("failed", "unreadable", 0)
    assert collection.listings.find(key("r5", PICHAU)) is None


@pytest.mark.parametrize(
    ("stage", "detail"),
    [
        ("open", "TimeoutError while opening terabyte"),
        ("search", 'TimeoutError while searching terabyte for "ryzen"'),
        ("refresh", "TimeoutError while refreshing https://terabyte.example/r5"),
    ],
)
def test_an_exception_ends_only_the_run_of_its_source(
    stage: str, detail: str, caplog: pytest.LogCaptureFixture
) -> None:
    error = TimeoutError("no price in\n<p>Review by Maria Souza</p>")
    collection = Collection(TERABYTE, KABUM, open_errors={TERABYTE.source_id: error} if stage == "open" else None)
    collection.store(seen("r5", source=TERABYTE))
    if stage == "search":
        collection.fakes[TERABYTE].answer_search("ryzen", error)
    if stage == "refresh":
        collection.fakes[TERABYTE].answer_refresh(key("r5", TERABYTE), error)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))

    terabyte, kabum = collection.collect("ryzen")

    assert (terabyte.status, terabyte.failure_kind) == ("failed", "unexpected")
    assert terabyte.failure_detail == detail
    stored = collection.run_of(terabyte).failure
    assert stored == ConnectorFailure(FailureKind.UNEXPECTED, detail)
    assert (kabum.status, kabum.snapshots) == ("completed", 1)
    assert [record.exc_info[1] for record in caplog.records if record.exc_info] == [error]  # the log has it all
    if stage != "open":
        assert collection.connectors.closed == [TERABYTE.source_id, KABUM.source_id]


def test_nothing_more_is_read_after_an_exception() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5"))
    collection.fakes[KABUM].answer_search("ryzen", RuntimeError("browser crashed"))

    collection.collect_one("ryzen", "b650")

    assert collection.fakes[KABUM].calls == [ProductQuery("ryzen")]


def test_an_error_while_closing_is_logged_and_does_not_change_the_result(caplog: pytest.LogCaptureFixture) -> None:
    collection = Collection(KABUM, PICHAU, close_errors={KABUM.source_id: RuntimeError("stuck window")})
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))

    with caplog.at_level(logging.ERROR):
        kabum, pichau = collection.collect("ryzen")

    assert (kabum.status, kabum.snapshots, kabum.failure_kind) == ("completed", 1, None)
    assert pichau.status == "completed"
    assert "closing kabum" in caplog.text


def test_a_connector_timing_out_on_every_read_fails_its_run() -> None:
    collection = Collection(TERABYTE, KABUM)
    collection.fakes[TERABYTE].answer_search("ryzen", Err(TIMEOUT))
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))

    terabyte, kabum = collection.collect("ryzen")

    assert (terabyte.status, terabyte.failure_kind, terabyte.failed_reads) == ("failed", "timeout", 1)
    assert kabum.status == "completed"


def test_the_command_succeeds_even_when_every_source_fails() -> None:
    errors: dict[SourceId, Exception] = {source.source_id: OSError("no browser") for source in (KABUM, PICHAU)}

    outcomes = Collection(KABUM, PICHAU, open_errors=errors).collect("ryzen")

    assert [outcome.status for outcome in outcomes] == ["failed", "failed"]


def test_one_failed_read_among_good_ones_is_counted_and_skipped() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"), seen("b"), seen("c"))
    for external_id in ("a", "c"):
        collection.fakes[KABUM].answer_refresh(key(external_id), Ok(seen(external_id, "90.00", at=ELEVEN)))
    collection.fakes[KABUM].answer_refresh(key("b"), Err(TIMEOUT))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("completed", 1, 2)
    assert collection.prices(key("c")) == ["100.00", "90.00"]
    assert collection.prices(key("b")) == ["100.00"]
    assert collection.listing(key("b")).is_open


def test_three_failed_reads_in_a_row_end_the_run_and_keep_what_was_stored() -> None:
    collection = Collection(KABUM)
    collection.store(*(seen(external_id) for external_id in "abcde"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", "90.00", at=ELEVEN)))
    for external_id in "bcd":
        collection.fakes[KABUM].answer_refresh(key(external_id), Err(TIMEOUT))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.failed_reads, outcome.snapshots) == ("failed", 3, 1)
    assert collection.fakes[KABUM].calls == [key(external_id) for external_id in "abcd"]
    assert collection.prices(key("a")) == ["100.00", "90.00"]


def test_three_failed_searches_in_a_row_skip_the_other_searches_and_the_refreshes() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"))
    for text in ("one", "two", "three"):
        collection.fakes[KABUM].answer_search(text, Err(TIMEOUT))

    outcome = collection.collect_one("one", "two", "three", "four")

    assert (outcome.status, outcome.failed_reads) == ("failed", 3)
    assert len(collection.fakes[KABUM].calls) == 3


def test_a_failed_run_is_stored_with_its_kind_detail_and_finish_time() -> None:
    clock = FakeClock(EIGHT)

    class SlowConnector(FakeSourceConnector):
        def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
            clock.advance(timedelta(minutes=5))
            return Err(TIMEOUT)

    runs = InMemoryCollectionRunRepository()
    connectors = InMemorySourceConnectors({KABUM: SlowConnector()})
    result = CollectOffersHandler(connectors, InMemoryListingRepository(), runs, clock).handle(CollectOffers(("r5",)))

    assert isinstance(result, Ok)
    [outcome] = result.value.runs
    run = runs.get(CollectionRunId(outcome.run_id))
    assert run is not None
    assert (run.status, run.failure, run.failed_reads) == (RunStatus.FAILED, TIMEOUT, 1)
    assert (run.started_at, run.finished_at) == (EIGHT, EIGHT + timedelta(minutes=5))


class BrokenListings(InMemoryListingRepository):
    def record(self, listing: Listing, snapshot: PriceSnapshot) -> None:
        raise OSError("disk full")


def test_a_repository_error_propagates_after_the_connector_is_closed() -> None:
    collection = Collection(KABUM, PICHAU, listings=BrokenListings())
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))

    with pytest.raises(OSError, match="disk full"):
        collection.collect("ryzen")

    assert collection.connectors.opened == [KABUM.source_id]
    assert collection.connectors.closed == [KABUM.source_id]


def test_the_run_stays_running_when_the_database_fails() -> None:
    added: list[CollectionRunId] = []

    class RecordingRuns(InMemoryCollectionRunRepository):
        def add(self, run: CollectionRun) -> None:
            added.append(run.run_id)
            super().add(run)

    collection = Collection(KABUM, listings=BrokenListings(), runs=RecordingRuns())
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))

    with pytest.raises(OSError, match="disk full"):
        collection.collect("ryzen")

    [run_id] = added
    run = collection.runs.get(run_id)
    assert run is not None
    assert run.status is RunStatus.RUNNING


def test_an_observation_that_breaks_a_rule_inside_the_connector_fails_the_run() -> None:
    class ZeroPriceConnector(FakeSourceConnector):
        def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
            return Ok((seen("r5", "0.00"),))

    connectors = InMemorySourceConnectors({KABUM: ZeroPriceConnector()})
    listings = InMemoryListingRepository()
    result = CollectOffersHandler(connectors, listings, InMemoryCollectionRunRepository(), FakeClock(EIGHT)).handle(
        CollectOffers(("r5",))
    )

    assert isinstance(result, Ok)
    [outcome] = result.value.runs
    assert (outcome.status, outcome.failure_kind) == ("failed", "unexpected")
    assert listings.find(key("r5")) is None
