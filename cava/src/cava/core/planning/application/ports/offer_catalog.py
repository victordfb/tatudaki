from typing import Protocol

from cava.core.planning.domain.offer import Offer, ShippingRule
from cava.core.planning.domain.values import OrderGroup, ProductId


class OfferCatalog(Protocol):
    def offers_for(self, product_ids: frozenset[ProductId]) -> tuple[Offer, ...]: ...

    def shipping_rules_for(self, order_groups: frozenset[OrderGroup]) -> tuple[ShippingRule, ...]: ...
