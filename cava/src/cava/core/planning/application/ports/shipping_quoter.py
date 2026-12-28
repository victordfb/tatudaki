from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from cava.core.planning.domain.offer import OfferId
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import OrderGroup


@dataclass(frozen=True, slots=True)
class PlannedBasket:
    """What a plan would buy from one order group: its offers and their units. It holds no destination."""

    order_group: OrderGroup
    items: tuple[tuple[OfferId, int], ...]

    def __post_init__(self) -> None:
        if not self.items or any(units < 1 for _, units in self.items):
            raise ValueError(f"a planned basket of {self.order_group.display_name} needs offers with units")


class ShippingQuoter(Protocol):
    """Real shipping quotes for baskets, to the workshop that the adapter was built for (BR-BP-36)."""

    def quote(self, baskets: Sequence[PlannedBasket]) -> Mapping[OrderGroup, QuotedShipping]:
        """It never raises for a source failure: a group it cannot quote is left out."""
        ...
