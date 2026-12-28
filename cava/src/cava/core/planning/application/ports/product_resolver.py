from dataclasses import dataclass
from typing import Protocol

from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.domain.shopping_list import LineRejection


@dataclass(frozen=True, slots=True)
class LineProducts:
    product_ids: tuple[str, ...] = ()  # in the order of the items, each once; none when rejected
    created_product_ids: tuple[str, ...] = ()
    rejection: LineRejection | None = None
    rejection_detail: str | None = None
    ignored_codes: tuple[str, ...] = ()


class ProductResolver(Protocol):
    def resolve(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LineProducts, ...]:
        """One answer per line, in order. Unknown products are created, so it changes data."""
        ...
