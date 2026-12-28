import logging
from collections.abc import Callable, Container, Iterator
from contextlib import contextmanager
from uuid import UUID

from cava.core.collection.application.commands.collect_offers import (
    CollectOffers,
    InvalidCollectionRequest,
    OffersCollected,
    SourceRunOutcome,
)
from cava.core.collection.application.ports.collection_run_repository import CollectionRunRepository
from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.domain.collection_run import CollectionRun, RunStatus
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class CollectOffersHandler:
    """Runs the sources one after the other: browser objects belong to one thread, and a failure stays in its run."""

    def __init__(
        self,
        connectors: SourceConnectors,
        listings: ListingRepository,
        runs: CollectionRunRepository,
        source_health: SourceHealthRepository,
        clock: Clock,
    ) -> None:
        self._connectors = connectors
        self._listings = listings
        self._runs = runs
        self._source_health = source_health
        self._clock = clock

    def handle(self, request: CollectOffers) -> Result[OffersCollected, InvalidCollectionRequest]:
        registered = {source.source_id.value: source for source in self._connectors.sources()}
        problems = _problems_of(request, registered)
        if problems:
            return Err(InvalidCollectionRequest(problems))
        queries = tuple(ProductQuery(text) for text in request.searches)
        selected = [registered[source] for source in request.sources or registered]
        refreshed = None if request.refresh_listing_ids is None else frozenset(request.refresh_listing_ids)
        runs = tuple(self._collect(source, queries, refreshed, request.failures_count_as_health) for source in selected)
        return Ok(OffersCollected(runs))

    def _collect(
        self,
        source: Source,
        queries: tuple[ProductQuery, ...],
        refreshed: frozenset[UUID] | None,
        failures_count_as_health: bool,
    ) -> SourceRunOutcome:
        run = CollectionRun.start(source.source_id, self._clock.now())
        self._runs.add(run)
        source_run = _SourceRun(run, self._listings, self._clock)
        with self._opened(source.source_id) as opened:
            match opened:
                case Ok(connector):
                    source_run.read(connector, queries, refreshed)
                case Err(failure):
                    source_run.abort(failure)
        source_run.finish()
        # Before the run: if the app dies in between, the source is already marked.
        health = self._update_health(source_run, failures_count_as_health)
        self._runs.save(source_run.run)
        outcome = source_run.outcome(health)
        if outcome.status == "failed":
            _logger.warning("Collection from %s failed: %s", source.name, outcome.failure_detail)
        return outcome

    def _update_health(self, source_run: _SourceRun, failures_count_as_health: bool) -> SourceHealth | None:
        previous = self._source_health.get(source_run.run.source_id)
        health = SourceHealth.after(source_run.run, source_run.results, previous)
        if health is not None and health.health is ConnectorHealth.FAILING and not failures_count_as_health:
            return health
        if health is not None and health is not previous:
            self._source_health.save(health)
        return health

    @contextmanager
    def _opened(self, source_id: SourceId) -> Iterator[Result[SourceConnector, ConnectorFailure]]:
        """Only opening and closing are guarded here; an error raised inside the block propagates after closing."""

        def enter() -> tuple[Callable[[], object], SourceConnector]:
            manager = self._connectors.open(source_id)
            connector = manager.__enter__()
            return lambda: manager.__exit__(None, None, None), connector

        match _guarded(enter, f"opening {source_id.value}"):
            case Err(failure):
                yield Err(failure)
            case Ok((close, connector)):
                try:
                    yield Ok(connector)
                finally:
                    _guarded(close, f"closing {source_id.value}")  # logged; it does not change the run's result


class _SourceRun:
    """The progress of one run of one source; every observation is stored as soon as it is read."""

    def __init__(self, run: CollectionRun, listings: ListingRepository, clock: Clock) -> None:
        self.run = run
        self._listings = listings
        self._clock = clock
        self._abort_failure: ConnectorFailure | None = None
        self._recorded_keys: set[ListingKey] = set()
        self._closed_listings = 0
        self._suspect_snapshots = 0

    def read(
        self, connector: SourceConnector, queries: tuple[ProductQuery, ...], refreshed: frozenset[UUID] | None = None
    ) -> None:
        # Taken before the searches, so that listings they discover are not read a second time.
        open_listings = [
            listing
            for listing in self._listings.open_listings_of(self.run.source_id)
            if refreshed is None or listing.listing_id.value in refreshed
        ]
        for query in queries:
            if self._must_stop:
                return
            self._search(connector, query)
        for listing in open_listings:
            if self._must_stop:
                return
            if listing.key not in self._recorded_keys:
                self._refresh(connector, listing)

    def abort(self, failure: ConnectorFailure) -> None:
        self._abort_failure = failure

    def finish(self) -> None:
        now = self._clock.now()
        self.run = self.run.finish(now) if self._abort_failure is None else self.run.fail(self._abort_failure, now)

    @property
    def results(self) -> int:
        return len(self._recorded_keys)

    def outcome(self, health: SourceHealth | None) -> SourceRunOutcome:
        failure = self.run.failure
        return SourceRunOutcome(
            run_id=self.run.run_id.value,
            source=self.run.source_id.value,
            status="failed" if self.run.status is RunStatus.FAILED else "completed",
            snapshots=self.results,
            suspect_snapshots=self._suspect_snapshots,
            closed_listings=self._closed_listings,
            failed_reads=self.run.failed_reads,
            failure_kind=None if failure is None else failure.kind.value,
            failure_detail=None if failure is None else failure.detail,
            health=None if health is None else health.health.value,
        )

    @property
    def _must_stop(self) -> bool:
        return self._abort_failure is not None or self.run.must_stop

    def _search(self, connector: SourceConnector, query: ProductQuery) -> None:
        def search() -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
            return connector.search(query).and_then(self._require_own_source)

        observations = self._read(search, f'searching {self.run.source_id.value} for "{query.text}"')
        for observation in observations or ():
            self._record(observation)

    def _refresh(self, connector: SourceConnector, listing: Listing) -> None:
        def refresh() -> Result[ObservedListing | ListingGone, ConnectorFailure]:
            return connector.refresh(listing).and_then(lambda answer: _require_same_page(answer, listing))

        match self._read(refresh, f"refreshing {listing.url}"):
            case ListingGone():
                self._close(listing)
            case ObservedListing() as observation:
                if observation.key != listing.key:  # the page now belongs to another seller (BR-COL-11)
                    self._close(listing)
                self._record(observation)

    def _read[T](self, call: Callable[[], Result[T, ConnectorFailure]], action: str) -> T | None:
        """The answer, or None after counting a failed read or aborting the run on an exception."""
        attempt = _guarded(call, action)
        if isinstance(attempt, Err):
            self.abort(attempt.error)
            return None
        result = attempt.value
        if isinstance(result, Err):
            _logger.warning("Failed read while %s: %s (%s)", action, result.error.detail, result.error.kind)
            self.run = self.run.read_failed(result.error)
            return None
        self.run = self.run.read_succeeded()
        return result.value

    def _record(self, observation: ObservedListing) -> None:
        if observation.key in self._recorded_keys:  # one snapshot per listing per run; the first one wins
            return
        known = self._listings.find(observation.key)
        listing = Listing.first_seen(observation) if known is None else known.updated_from(observation)
        last_valid = None if known is None else self._listings.last_valid_snapshot_of(known.listing_id)
        snapshot = PriceSnapshot.of(observation, listing.listing_id, self.run.run_id, last_valid)
        self._listings.record(listing, snapshot)
        if snapshot.suspect:
            self._suspect_snapshots += 1
            _logger.warning("Suspect price at %s, far off the last valid one", listing.url)
        self._recorded_keys.add(observation.key)

    def _close(self, listing: Listing) -> None:
        self._listings.save(listing.closed(self._clock.now()))
        self._closed_listings += 1

    def _require_own_source(
        self, observations: tuple[ObservedListing, ...]
    ) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        for observation in observations:
            if observation.source_id != self.run.source_id:
                return Err(_foreign_answer(f"a search result belongs to {observation.source_id.value}"))
        return Ok(observations)


def _require_same_page(
    answer: ObservedListing | ListingGone, listing: Listing
) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    match answer:
        case ObservedListing(source_id=source_id, external_id=external_id) if (source_id, external_id) != (
            listing.source_id,
            listing.external_id,
        ):
            return Err(
                _foreign_answer(f"listing {listing.external_id} answered as {source_id.value} listing {external_id}")
            )
        case _:
            return Ok(answer)


def _foreign_answer(detail: str) -> ConnectorFailure:
    return ConnectorFailure(FailureKind.UNREADABLE, detail)


def _guarded[T](call: Callable[[], T], action: str) -> Result[T, ConnectorFailure]:
    """Turns any exception into a failure: connectors depend on sites nobody here controls (BR-COL-6)."""
    try:
        return Ok(call())
    except Exception as error:
        # The message may quote the page, personal data included, so it goes to the log and never to the database.
        _logger.exception("Unexpected error while %s", action)
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, f"{type(error).__name__} while {action}"))


def _problems_of(request: CollectOffers, registered: Container[str]) -> tuple[str, ...]:
    problems = [
        f"search {number}: the text is blank"
        for number, text in enumerate(request.searches, start=1)
        if not text.strip()
    ]
    for source in dict.fromkeys(request.sources):
        if source not in registered:
            problems.append(f"unknown source {source}")
        if request.sources.count(source) > 1:
            problems.append(f"source {source} is listed twice")
    return tuple(problems)
