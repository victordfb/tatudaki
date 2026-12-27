from typing import Protocol

from cava.core.planning.domain.offer import Offer, PixDiscountRule, ShippingRule
from cava.core.planning.domain.values import OrderGroup, ProductId


class OfferCatalog(Protocol):
    def offers_for(self, product_ids: frozenset[ProductId]) -> tuple[Offer, ...]: ...

    def shipping_rules_for(self, order_groups: frozenset[OrderGroup]) -> tuple[ShippingRule, ...]: ...

    def pix_rules_for(self, sources: frozenset[str]) -> tuple[PixDiscountRule, ...]: ...

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        """The given sources whose connector health is Failing; Blocked ones are not included (BR-BP-4)."""
        ...
