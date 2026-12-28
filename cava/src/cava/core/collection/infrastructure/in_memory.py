import dataclasses
from collections.abc import Iterator, Mapping, Set
from contextlib import contextmanager
from datetime import datetime

from cava.core.collection.application.ports.source_connector import SourceConnector
from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.price_point import PricePoint
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.domain.source_health import SourceHealth
from cava.core.shared_kernel.result import Ok, Result


class InMemoryCollectionRunRepository:
    def __init__(self) -> None:
        self._runs: dict[CollectionRunId, CollectionRun] = {}

    def add(self, run: CollectionRun) -> None:
        if run.run_id in self._runs:
            raise ValueError(f"run {run.run_id.value} was already added")
        self._runs[run.run_id] = run

    def save(self, run: CollectionRun) -> None:
        if run.run_id not in self._runs:
            raise ValueError(f"run {run.run_id.value} was never added")
        self._runs[run.run_id] = run

    def get(self, run_id: CollectionRunId) -> CollectionRun | None:
        return self._runs.get(run_id)


class InMemorySourceHealthRepository:
    def __init__(self) -> None:
        self._health_by_source: dict[SourceId, SourceHealth] = {}

    def get(self, source_id: SourceId) -> SourceHealth | None:
        return self._health_by_source.get(source_id)

    def save(self, health: SourceHealth) -> None:
        self._health_by_source[health.source_id] = health

    def list_all(self) -> tuple[SourceHealth, ...]:
        return tuple(self._health_by_source[source_id] for source_id in sorted(self._health_by_source))


class InMemoryListingRepository:
    def __init__(self) -> None:
        self._listings: dict[ListingKey, Listing] = {}
        self._sellers: dict[tuple[SourceId, str], Seller] = {}
        self._snapshots: dict[tuple[ListingId, CollectionRunId], PriceSnapshot] = {}

    def find(self, key: ListingKey) -> Listing | None:
        listing = self._listings.get(key)
        return None if listing is None else self._with_latest_seller(listing)

    def get(self, listing_id: ListingId) -> Listing | None:
        return next(
            (
                self._with_latest_seller(listing)
                for listing in self._listings.values()
                if listing.listing_id == listing_id
            ),
            None,
        )

    def open_listings(self) -> tuple[Listing, ...]:
        open_listings = [self._with_latest_seller(listing) for listing in self._listings.values() if listing.is_open]
        return tuple(sorted(open_listings, key=lambda listing: listing.listing_id.value))

    def open_listings_of(self, source_id: SourceId) -> tuple[Listing, ...]:
        return tuple(listing for listing in self.open_listings() if listing.source_id == source_id)

    def open_listings_linked_to(self, product_ids: Set[str]) -> tuple[Listing, ...]:
        return tuple(listing for listing in self.open_listings() if listing.product_id in product_ids)

    def record(self, listing: Listing, snapshot: PriceSnapshot) -> None:
        snapshot_key = (snapshot.listing_id, snapshot.run_id)
        if snapshot.listing_id != listing.listing_id:
            raise ValueError(f"the snapshot belongs to listing {snapshot.listing_id.value}")
        if snapshot_key in self._snapshots:
            raise ValueError(f"listing {listing.listing_id.value} already has a snapshot of this run")
        self._sellers[(listing.source_id, listing.seller.external_id)] = listing.seller
        self._listings[listing.key] = listing
        self._snapshots[snapshot_key] = snapshot

    def save(self, listing: Listing) -> None:
        self._sellers.setdefault((listing.source_id, listing.seller.external_id), listing.seller)
        self._listings[listing.key] = listing

    def snapshots_of(self, listing_id: ListingId) -> tuple[PriceSnapshot, ...]:
        snapshots = [snapshot for snapshot in self._snapshots.values() if snapshot.listing_id == listing_id]
        return tuple(sorted(snapshots, key=lambda snapshot: (snapshot.seen_at, snapshot.run_id.value)))

    def last_valid_snapshot_of(self, listing_id: ListingId) -> PriceSnapshot | None:
        return next(
            (
                snapshot
                for snapshot in reversed(self.snapshots_of(listing_id))
                if not snapshot.suspect and (snapshot.card_price is not None or snapshot.pix_price is not None)
            ),
            None,
        )

    def newest_trusted_snapshots_of(self, listing_ids: Set[ListingId]) -> Mapping[ListingId, PriceSnapshot]:
        return {
            listing_id: trusted[-1]
            for listing_id in listing_ids
            if (trusted := [snapshot for snapshot in self.snapshots_of(listing_id) if not snapshot.suspect])
        }

    def price_points_linked_to(
        self, product_ids: Set[str], since: datetime, before: datetime
    ) -> tuple[PricePoint, ...]:
        by_id = {listing.listing_id: listing for listing in self._listings.values()}
        points: list[PricePoint] = []
        for snapshot in self._snapshots.values():
            listing = by_id[snapshot.listing_id]
            prices = [price for price in (snapshot.card_price, snapshot.pix_price) if price is not None]
            if (
                listing.product_id in product_ids
                and listing.condition is Condition.NEW
                and not snapshot.suspect
                and prices
                and (snapshot.stock is None or snapshot.stock > 0)
                and since <= snapshot.seen_at < before
            ):
                points.append(PricePoint(str(listing.product_id), listing.source_id, snapshot.seen_at, min(prices)))
        return tuple(sorted(points, key=lambda point: (point.seen_at, point.product_id, point.source_id.value)))

    def _with_latest_seller(self, listing: Listing) -> Listing:
        seller = self._sellers[(listing.source_id, listing.seller.external_id)]
        return dataclasses.replace(listing, seller=seller)


type SearchAnswer = Result[tuple[ObservedListing, ...], ConnectorFailure] | Exception
type RefreshAnswer = Result[ObservedListing | ListingGone, ConnectorFailure] | Exception
type ShippingQuoteAnswer = Result[ShippingQuote | None, ConnectorFailure] | Exception


class FakeSourceConnector:
    """A connector with scripted answers; an exception as an answer is raised. It records its calls in order.

    A search without a script finds nothing; a refresh without one raises, because the script forgot a listing.
    """

    def __init__(
        self,
        searches: Mapping[str, SearchAnswer] | None = None,
        refreshes: Mapping[ListingKey, RefreshAnswer] | None = None,
        shipping_quotes: Mapping[BasketKey, ShippingQuoteAnswer] | None = None,
    ) -> None:
        self._searches = dict(searches or {})
        self._refreshes = dict(refreshes or {})
        self._shipping_quotes = dict(shipping_quotes or {})
        self.calls: list[ProductQuery | ListingKey] = []
        self.quote_calls: list[tuple[tuple[BasketItem, ...], Cep]] = []

    def answer_search(self, text: str, answer: SearchAnswer) -> None:
        self._searches[text] = answer

    def answer_refresh(self, key: ListingKey, answer: RefreshAnswer) -> None:
        self._refreshes[key] = answer

    def answer_shipping_quote(self, basket: tuple[BasketItem, ...], answer: ShippingQuoteAnswer) -> None:
        self._shipping_quotes[BasketKey.of(basket)] = answer

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]:
        self.calls.append(query)
        answer = self._searches.get(query.text, Ok(()))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
        self.calls.append(listing.key)
        answer = self._refreshes.get(listing.key)
        if answer is None:
            raise LookupError(f"no scripted answer for listing {listing.external_id}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        """A basket without a script is not delivered; its calls are in `quote_calls`, apart from `calls`."""
        self.quote_calls.append((basket, cep))
        answer = self._shipping_quotes.get(BasketKey.of(basket), Ok(None)) if basket else Ok(None)
        if isinstance(answer, Exception):
            raise answer
        return answer


class InMemoryShippingQuoteRepository:
    def __init__(self) -> None:
        self._quotes: list[StoredShippingQuote] = []

    def add(self, quote: StoredShippingQuote) -> None:
        self._quotes.append(quote)

    def newest_for(self, source_id: SourceId, cep: Cep, basket: BasketKey) -> StoredShippingQuote | None:
        matching = [
            quote for quote in self._quotes if (quote.source_id, quote.cep, quote.basket) == (source_id, cep, basket)
        ]
        return max(matching, key=lambda quote: quote.quoted_at, default=None)


class InMemorySourceConnectors:
    """Hands out ready connectors and records which sources were opened and closed."""

    def __init__(
        self,
        connectors: Mapping[Source, SourceConnector],
        open_errors: Mapping[SourceId, Exception] | None = None,
        close_errors: Mapping[SourceId, Exception] | None = None,
    ) -> None:
        self._sources = tuple(connectors)
        self._connector_by_id = {source.source_id: connector for source, connector in connectors.items()}
        self._open_errors = dict(open_errors or {})
        self._close_errors = dict(close_errors or {})
        self.opened: list[SourceId] = []
        self.closed: list[SourceId] = []

    def sources(self) -> tuple[Source, ...]:
        return self._sources

    @contextmanager
    def open(self, source_id: SourceId) -> Iterator[SourceConnector]:
        if source_id in self._open_errors:
            raise self._open_errors[source_id]
        self.opened.append(source_id)
        try:
            yield self._connector_by_id[source_id]
        finally:
            self.closed.append(source_id)
            if source_id in self._close_errors:
                raise self._close_errors[source_id]
