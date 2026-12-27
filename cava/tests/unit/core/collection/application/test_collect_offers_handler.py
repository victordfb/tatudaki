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
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import HealthReason, SourceHealth
from cava.core.collection.infrastructure.in_memory import (
    FakeSourceConnector,
    InMemoryCollectionRunRepository,
    InMemoryListingRepository,
    InMemorySourceConnectors,
    InMemorySourceHealthRepository,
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
HUMAN_CHECK = ConnectorFailure(FailureKind.HUMAN_CHECK, "https://kabum.example/2 asked for a human check")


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
        source_health: InMemorySourceHealthRepository | None = None,
    ) -> None:
        self.clock = FakeClock(EIGHT)
        self.fakes = {source: FakeSourceConnector() for source in sources}
        self.connectors = InMemorySourceConnectors(self.fakes, open_errors, close_errors)
        self.listings = listings or InMemoryListingRepository()
        self.runs = runs or InMemoryCollectionRunRepository()
        self.source_health = source_health or InMemorySourceHealthRepository()
        self.handler = CollectOffersHandler(self.connectors, self.listings, self.runs, self.source_health, self.clock)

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

    def suspects(self, listing_key: ListingKey) -> list[bool]:
        return [snapshot.suspect for snapshot in self.listings.snapshots_of(self.listing(listing_key).listing_id)]

    def refresh_at(self, price: str | None, at: datetime, *, stock: int | None = None) -> SourceRunOutcome:
        """One run that reads the listing "r5" again."""
        observation = replace(seen("r5", stock=stock, at=at), card_price=None if price is None else Money.of(price))
        self.fakes[KABUM].answer_refresh(key("r5"), Ok(observation))
        return self.collect_one()

    def health_of(self, source: Source = KABUM) -> SourceHealth | None:
        return self.source_health.get(source.source_id)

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
    handler = CollectOffersHandler(
        connectors, InMemoryListingRepository(), runs, InMemorySourceHealthRepository(), clock
    )
    result = handler.handle(CollectOffers(("r5",)))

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
    handler = CollectOffersHandler(
        connectors,
        listings,
        InMemoryCollectionRunRepository(),
        InMemorySourceHealthRepository(),
        FakeClock(EIGHT),
    )
    result = handler.handle(CollectOffers(("r5",)))

    assert isinstance(result, Ok)
    [outcome] = result.value.runs
    assert (outcome.status, outcome.failure_kind) == ("failed", "unexpected")
    assert listings.find(key("r5")) is None


# Suspect prices


def test_a_suspect_price_is_stored_marked_counted_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"), seen("b650", "900.00"))
    collection.fakes[KABUM].answer_refresh(key("b650"), Ok(seen("b650", "890.00", at=ELEVEN)))

    outcome = collection.refresh_at("429.99", ELEVEN)

    assert (outcome.status, outcome.snapshots, outcome.suspect_snapshots) == ("completed", 2, 1)
    assert outcome.health == "healthy"
    assert collection.prices(key("r5")) == ["4299.90", "429.99"]
    assert collection.suspects(key("r5")) == [False, True]
    assert collection.suspects(key("b650")) == [False, False]
    [warning] = [record.getMessage() for record in caplog.records if "uspect" in record.getMessage()]
    assert "https://kabum.example/r5" in warning


def test_a_suspect_price_never_becomes_the_base() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"))

    outcomes = [
        collection.refresh_at(price, ELEVEN + timedelta(hours=hour))
        for hour, price in enumerate(("429.99", "429.99", "4199.90", "419.99"))
    ]

    assert [outcome.suspect_snapshots for outcome in outcomes] == [1, 1, 0, 1]
    assert collection.suspects(key("r5")) == [False, True, True, False, True]


def test_the_base_skips_snapshots_without_a_price() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"))

    without_price = collection.refresh_at(None, ELEVEN, stock=0)
    after_it = collection.refresh_at("429.99", ELEVEN + timedelta(hours=1))

    assert (without_price.suspect_snapshots, after_it.suspect_snapshots) == (0, 1)


def test_an_out_of_stock_snapshot_with_a_price_is_a_valid_base() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"))

    collection.refresh_at("1000.00", ELEVEN, stock=0)
    outcome = collection.refresh_at("100.01", ELEVEN + timedelta(hours=1))

    assert outcome.suspect_snapshots == 0  # it would be against 4,299.90


def test_the_first_price_of_a_listing_is_never_suspect() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90", seller="old"))
    collection.fakes[KABUM].answer_refresh(key("r5", seller="old"), Ok(seen("r5", "1.00", seller="new", at=ELEVEN)))

    outcome = collection.collect_one()

    assert (outcome.snapshots, outcome.closed_listings, outcome.suspect_snapshots) == (1, 1, 0)
    assert collection.suspects(key("r5", seller="new")) == [False]


def test_a_closed_listing_found_again_with_an_outlier_is_reopened_with_a_suspect_price() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"))
    collection.listings.save(collection.listing(key("r5")).closed(EIGHT))
    collection.fakes[KABUM].answer_search("ryzen", Ok((replace(seen("r5", "429.99", at=ELEVEN), title="Renamed"),)))

    outcome = collection.collect_one("ryzen")

    assert (outcome.snapshots, outcome.suspect_snapshots) == (1, 1)
    assert collection.listing(key("r5")).is_open
    assert collection.listing(key("r5")).title == "Renamed"  # only the price is in doubt


# Health


def test_a_run_with_only_suspect_prices_is_healthy() -> None:
    collection = Collection(KABUM)
    collection.store(seen("r5", "4299.90"))

    outcome = collection.refresh_at("429.99", ELEVEN)

    health = collection.health_of()
    assert health is not None
    assert (outcome.health, health.health, health.last_run_results) == ("healthy", ConnectorHealth.HEALTHY, 1)


def test_one_result_keeps_a_source_healthy_even_when_its_run_failed() -> None:
    collection = Collection(KABUM)
    collection.store(*(seen(external_id) for external_id in "abcd"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", at=ELEVEN)))
    for external_id in "bcd":
        collection.fakes[KABUM].answer_refresh(key(external_id), Err(TIMEOUT))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.snapshots, outcome.health) == ("failed", 1, "healthy")


def test_a_first_run_without_results_is_healthy_when_it_completes_and_failing_when_it_fails() -> None:
    collection = Collection(KABUM, PICHAU)
    collection.fakes[PICHAU].answer_search("ryzen", Err(TIMEOUT))

    kabum, pichau = collection.collect("ryzen")

    assert (kabum.status, kabum.health) == ("completed", "healthy")
    assert (pichau.status, pichau.health) == ("failed", "failing")


def test_a_run_without_results_after_one_with_results_is_failing_until_the_next_result() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))
    first = collection.collect_one("ryzen")
    collection.fakes[KABUM].answer_search("ryzen", Ok(()))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(ListingGone()))
    empty = [collection.collect_one("ryzen") for _ in range(2)]
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5", at=ELEVEN),)))
    recovered = collection.collect_one("ryzen")

    assert [outcome.status for outcome in (first, *empty, recovered)] == ["completed"] * 4
    assert [outcome.health for outcome in (first, *empty, recovered)] == ["healthy", "failing", "failing", "healthy"]


def test_a_run_that_asked_for_nothing_leaves_the_health_as_it_was() -> None:
    collection = Collection(KABUM)

    assert collection.collect_one().health is None
    assert collection.health_of() is None

    collection.fakes[KABUM].answer_search("ryzen", Err(TIMEOUT))
    collection.collect_one("ryzen")
    before = collection.health_of()
    collection.clock.set(ELEVEN)

    assert collection.collect_one().health == "failing"
    assert collection.health_of() == before


def test_a_connector_that_cannot_be_opened_makes_its_source_failing() -> None:
    collection = Collection(KABUM, PICHAU, open_errors={KABUM.source_id: OSError("no browser")})

    kabum, pichau = collection.collect("ryzen")

    health = collection.health_of()
    assert health is not None
    assert (kabum.health, health.reason, health.offers_are_stale) == ("failing", HealthReason.RUN_FAILED, True)
    assert pichau.health == "healthy"


# Human check


def test_a_human_check_in_the_middle_keeps_what_was_stored_and_reads_nothing_more() -> None:
    collection = Collection(KABUM, PICHAU)
    collection.store(*(seen(external_id) for external_id in "abc"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", "90.00", at=ELEVEN)))
    collection.fakes[KABUM].answer_refresh(key("b"), Err(HUMAN_CHECK))

    kabum, pichau = collection.collect()

    assert collection.fakes[KABUM].calls == [key("a"), key("b")]
    assert collection.prices(key("a")) == ["100.00", "90.00"]
    assert (kabum.status, kabum.failure_kind, kabum.snapshots) == ("failed", "human_check", 1)
    assert (kabum.failure_detail, kabum.health) == (HUMAN_CHECK.detail, "blocked")
    assert pichau.status == "completed"


def test_a_human_check_in_a_search_skips_the_other_searches_and_the_refreshes() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"))
    collection.fakes[KABUM].answer_search("one", Err(HUMAN_CHECK))

    outcome = collection.collect_one("one", "two")

    assert collection.fakes[KABUM].calls == [ProductQuery("one")]
    assert (outcome.failed_reads, outcome.health) == (1, "blocked")


def test_a_human_check_at_the_last_page_blocks_the_source_despite_its_results() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"), seen("b"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", at=ELEVEN)))
    collection.fakes[KABUM].answer_refresh(key("b"), Err(HUMAN_CHECK))

    outcome = collection.collect_one()

    assert (outcome.status, outcome.snapshots, outcome.health) == ("failed", 1, "blocked")


def test_the_next_run_reads_a_blocked_source_again() -> None:
    collection = Collection(KABUM)
    collection.fakes[KABUM].answer_search("ryzen", Err(HUMAN_CHECK))
    blocked = [collection.collect_one("ryzen", "b650") for _ in range(2)]
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))
    healthy = collection.collect_one("ryzen", "b650")

    assert [outcome.health for outcome in (*blocked, healthy)] == ["blocked", "blocked", "healthy"]
    assert collection.fakes[KABUM].calls == [ProductQuery(text) for text in ("ryzen", "ryzen", "ryzen", "b650")]


# Order of saving


def test_the_health_is_saved_before_the_run() -> None:
    saved: list[str] = []

    class RecordingRuns(InMemoryCollectionRunRepository):
        def add(self, run: CollectionRun) -> None:
            saved.append("run started")
            super().add(run)

        def save(self, run: CollectionRun) -> None:
            saved.append("run finished")
            super().save(run)

    class RecordingHealth(InMemorySourceHealthRepository):
        def save(self, health: SourceHealth) -> None:
            saved.append("health")
            super().save(health)

    Collection(KABUM, runs=RecordingRuns(), source_health=RecordingHealth()).collect("ryzen")

    assert saved == ["run started", "health", "run finished"]


def test_a_database_error_while_saving_the_health_propagates_and_keeps_the_old_one() -> None:
    class FailingHealth(InMemorySourceHealthRepository):
        broken = False

        def save(self, health: SourceHealth) -> None:
            if self.broken:
                raise OSError("disk full")
            super().save(health)

    stored = FailingHealth()
    collection = Collection(KABUM, source_health=stored)
    collection.fakes[KABUM].answer_search("ryzen", Ok((seen("r5"),)))
    collection.collect_one("ryzen")
    before = collection.health_of()
    stored.broken = True
    collection.fakes[KABUM].answer_search("ryzen", Ok(()))
    collection.fakes[KABUM].answer_refresh(key("r5"), Ok(ListingGone()))

    with pytest.raises(OSError, match="disk full"):
        collection.collect("ryzen")

    assert before is not None
    assert collection.health_of() == before
