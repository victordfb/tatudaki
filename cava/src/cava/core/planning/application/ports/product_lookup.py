from dataclasses import dataclass
from typing import Protocol

from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.domain.shopping_list import LineRejection


@dataclass(frozen=True, slots=True)
class LookedUpProduct:
    product_id: str
    name: str


@dataclass(frozen=True, slots=True)
class LookedUpLine:
    products: tuple[LookedUpProduct, ...] = ()  # of the items already known; none when rejected
    rejection: LineRejection | None = None
    rejection_detail: str | None = None


class ProductLookup(Protocol):
    def find(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LookedUpLine, ...]:
        """One answer per line, in order. Unknown products stay unknown: it changes nothing."""
        ...
