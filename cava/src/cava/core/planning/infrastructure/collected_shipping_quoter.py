import logging
from collections.abc import Mapping, Sequence
from uuid import UUID

from cava.core.collection.application.commands.quote_basket_shipping import Failed, NotDelivered, Quoted
from cava.core.collection.application.handlers.quote_basket_shipping_handler import QuoteBasketShippingHandler
from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import ListingId
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.domain.source import Source, SourceId
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import OrderGroup

_logger = logging.getLogger(__name__)


class CollectedShippingQuoter:
    """Quotes planned baskets from the collected sources; with `CollectedOfferCatalog`, the only planning module
    that knows collection. The destination is the workshop CEP it was built with, and nothing else (BR-BP-36).

    A source is opened once per call. A failure is logged without page content and leaves the group unquoted.
    """

    def __init__(
        self,
        listings: ListingRepository,
        quotes: QuoteBasketShippingHandler,
        sources: Sequence[Source],
        workshop_cep: Cep,
    ) -> None:
        self._listings = listings
        self._quotes = quotes
        self._source_by_name = {source.name: source.source_id for source in sources}
        self._workshop_cep = workshop_cep

    def quote(self, baskets: Sequence[PlannedBasket]) -> Mapping[OrderGroup, QuotedShipping]:
        quoted: dict[OrderGroup, QuotedShipping] = {}
        for source_id, source_baskets in self._by_source(baskets).items():
            quoted.update(self._quote_source(source_id, source_baskets))
        return quoted

    def _by_source(
        self, baskets: Sequence[PlannedBasket]
    ) -> dict[SourceId, list[tuple[OrderGroup, tuple[BasketItem, ...]]]]:
        by_source: dict[SourceId, list[tuple[OrderGroup, tuple[BasketItem, ...]]]] = {}
        for basket in baskets:
            source_id = self._source_by_name.get(basket.order_group.source)
            if source_id is None:
                _logger.warning(
                    "Shipping of %s is not quoted: not a registered source", basket.order_group.display_name
                )
                continue
            items = self._items_of(basket)
            if items is None:
                _logger.warning(
                    "Shipping of %s is not quoted: an offer has no listing", basket.order_group.display_name
                )
                continue
            by_source.setdefault(source_id, []).append((basket.order_group, items))
        return by_source

    def _items_of(self, basket: PlannedBasket) -> tuple[BasketItem, ...] | None:
        items = []
        for offer_id, units in basket.items:
            try:
                listing_id = ListingId(UUID(offer_id.value))
            except ValueError:
                return None
            listing = self._listings.get(listing_id)
            if listing is None:
                return None
            items.append(BasketItem(listing.key, units, listing.url))
        return tuple(items)

    def _quote_source(
        self, source_id: SourceId, baskets: list[tuple[OrderGroup, tuple[BasketItem, ...]]]
    ) -> dict[OrderGroup, QuotedShipping]:
        try:
            outcomes = self._quotes.quote_baskets(source_id, self._workshop_cep, [items for _, items in baskets])
        except Exception:
            _logger.exception("Shipping quotes of %s ended with an unexpected error", source_id.value)
            outcomes = tuple(
                Failed(ConnectorFailure(FailureKind.UNEXPECTED, "the connector raised an exception")) for _ in baskets
            )
        quoted: dict[OrderGroup, QuotedShipping] = {}
        for (group, _), outcome in zip(baskets, outcomes, strict=True):
            match outcome:
                case Quoted(quote):
                    quoted[group] = QuotedShipping(quote.fee, quote.delivery_business_days)
                case NotDelivered():
                    _logger.warning(
                        "%s does not deliver the basket to the workshop; its rule is kept", group.display_name
                    )
                case Failed(failure):
                    _logger.warning(
                        "Shipping of %s is not quoted: %s (%s)", group.display_name, failure.detail, failure.kind
                    )
        return quoted
