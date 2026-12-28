from typing import Protocol

from cava.core.planning.domain.offer import Offer, PixDiscountRule, ShippingRule
from cava.core.planning.domain.values import OrderGroup, ProductId


class OfferCatalog(Protocol):
    def offers_for(self, product_ids: frozenset[ProductId]) -> tuple[Offer, ...]: ...

    def shipping_rules_for(self, order_groups: frozenset[OrderGroup]) -> tuple[ShippingRule, ...]: ...

    def pix_rules_for(self, sources: frozenset[str]) -> tuple[PixDiscountRule, ...]: ...

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        """The given sources whose offers are all stale (BR-BP-4): the Failing ones, and the Blocked ones
        that were Failing before and have not given good data since."""
        ...

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        """How many listings may be of these products, but a person must decide (BR-IDN-9); each counts once."""
        ...
