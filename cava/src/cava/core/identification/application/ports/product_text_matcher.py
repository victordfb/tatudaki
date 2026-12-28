from collections.abc import Set
from typing import Protocol

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.text_match import TextMatch


class ProductTextComparison(Protocol):
    """Compares listings with the products that were known when it was made."""

    def match(self, listing: CollectedListing, rejected: Set[ProductId] = frozenset()) -> TextMatch:
        """The rejected products count as unknown."""
        ...


class ProductTextMatcher(Protocol):
    def with_known_products(self) -> ProductTextComparison:
        """Reads the products once; make one per run, not one per listing."""
        ...
