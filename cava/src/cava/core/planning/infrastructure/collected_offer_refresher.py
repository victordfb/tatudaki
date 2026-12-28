import logging
from datetime import datetime, timedelta

from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.source import Source, SourceId
from cava.core.planning.application.ports.offer_refresher import OfferRefresh
from cava.core.planning.domain.values import ProductId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok

_logger = logging.getLogger(__name__)


class CollectedOfferRefresher:
    """Reads again the stale open listings of the requested products, on their own sources only (BR-BP-28).

    The third planning module that knows collection. It never raises: a failure is logged and answered as the failed
    sources, and a source that needs a human check is not touched.
    """

    def __init__(
        self,
        listings: ListingRepository,
        source_health: SourceHealthRepository,
        source_connectors: SourceConnectors,
        collect_offers: CollectOffersHandler,
        clock: Clock,
    ) -> None:
        self._listings = listings
        self._source_health = source_health
        self._source_connectors = source_connectors
        self._collect_offers = collect_offers
        self._clock = clock

    def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
        tried: set[str] = set()
        try:
            return self._refresh(product_ids, older_than, now, tried)
        except Exception:
            # The message may quote a page, so it goes to the log and never to the plan.
            _logger.exception("Refreshing the offers of %d products failed", len(product_ids))
            return OfferRefresh(True, tuple(sorted(tried)))

    def _refresh(
        self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime, tried: set[str]
    ) -> OfferRefresh:
        sources = {source.source_id: source for source in self._source_connectors.sources()}
        stale = self._stale_listings(product_ids, older_than, now, sources)
        if not stale:
            return OfferRefresh(False)
        tried.update(sources[listing.source_id].name for listing in stale)
        blocked = {
            source_id
            for source_id in {listing.source_id for listing in stale}
            if (health := self._source_health.get(source_id)) is not None and health.health is ConnectorHealth.BLOCKED
        }
        failed = {sources[source_id].name for source_id in blocked}
        to_read = [listing for listing in stale if listing.source_id not in blocked]
        if to_read:
            failed |= self._read(to_read, sources)
        return OfferRefresh(True, tuple(sorted(failed)))

    def _stale_listings(
        self,
        product_ids: frozenset[ProductId],
        older_than: timedelta,
        now: datetime,
        sources: dict[SourceId, Source],
    ) -> list[Listing]:
        open_listings = [
            listing
            for listing in self._listings.open_listings_linked_to({product_id.value for product_id in product_ids})
            if listing.source_id in sources
        ]
        snapshots = self._listings.newest_trusted_snapshots_of({listing.listing_id for listing in open_listings})
        return [
            listing
            for listing in open_listings
            if (snapshot := snapshots.get(listing.listing_id)) is not None and now - snapshot.seen_at > older_than
        ]

    def _read(self, to_read: list[Listing], sources: dict[SourceId, Source]) -> set[str]:
        started = self._clock.now()
        source_ids = tuple(sorted({listing.source_id.value for listing in to_read}))
        request = CollectOffers(
            searches=(),
            sources=source_ids,
            refresh_listing_ids=tuple(listing.listing_id.value for listing in to_read),
            failures_count_as_health=False,
        )
        failed_runs: set[str] = set()
        match self._collect_offers.handle(request):
            case Err(invalid):
                _logger.warning("The refresh before planning was refused: %s", invalid.message)
                return {sources[listing.source_id].name for listing in to_read}
            case Ok(collected):
                failed_runs = {run.source for run in collected.runs if run.status == "failed"}
        newest = self._listings.newest_trusted_snapshots_of({listing.listing_id for listing in to_read})
        failed: set[str] = set()
        for listing in to_read:
            name = sources[listing.source_id].name
            if listing.source_id.value in failed_runs:
                failed.add(name)
                continue
            current = self._listings.get(listing.listing_id)
            if current is not None and not current.is_open:
                continue  # the page is gone: refreshed, and the offer disappears
            snapshot = newest.get(listing.listing_id)
            if snapshot is None or snapshot.seen_at < started:
                failed.add(name)
        return failed
