from typing import Protocol

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.shared_kernel.result import Result


class SourceConnector(Protocol):
    """Reads one source. An `Err` is one failed read; an exception ends the source's run."""

    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]: ...

    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]: ...

    def shipping_quote(
        self, basket: tuple[BasketItem, ...], cep: Cep
    ) -> Result[ShippingQuote | None, ConnectorFailure]:
        """None: the source does not deliver this basket to the CEP."""
        ...

    def health(self) -> ConnectorHealth: ...
