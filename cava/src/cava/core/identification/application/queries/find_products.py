from dataclasses import dataclass
from typing import Literal, Never
from uuid import UUID

from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives only, never identification-domain types.


@dataclass(frozen=True, slots=True)
class FoundProduct:
    product_id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class FoundLine:
    products: tuple[FoundProduct, ...] = ()  # of the items already known, each once; none when rejected
    rejection: Literal["identifier_conflict", "no_usable_identifier", "ambiguous_model"] | None = None
    detail: str | None = None  # why, naming the item and the products; only when rejected


@dataclass(frozen=True, slots=True)
class ProductsFound:
    lines: tuple[FoundLine, ...]  # one per requested line, in order


@dataclass(frozen=True, slots=True)
class FindProducts(Query[ProductsFound, Never]):
    """Finds the known products of each line's items; unlike `ResolveProducts` it creates and watches nothing."""

    lines: tuple[tuple[RequestedItem, ...], ...]  # the items a line accepts, the main one first
