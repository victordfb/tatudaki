from dataclasses import dataclass
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never identification-domain types.


@dataclass(frozen=True, slots=True)
class RequestedItem:
    """One product as a person or another system describes it; the texts are not validated."""

    ean: str | None = None
    mpn: str | None = None
    brand: str | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedLine:
    product_ids: tuple[UUID, ...] = ()  # in the order of the items, each once; none when rejected
    created_product_ids: tuple[UUID, ...] = ()
    rejection: Literal["identifier_conflict", "no_usable_identifier", "ambiguous_model"] | None = None
    detail: str | None = None  # why, naming the item and the products; only when rejected
    ignored_codes: tuple[str, ...] = ()  # as given: they cannot be used, and the other codes still counted


@dataclass(frozen=True, slots=True)
class ProductsResolved:
    lines: tuple[ResolvedLine, ...]  # one per requested line, in order


@dataclass(frozen=True, slots=True)
class ResolveProducts(Command[ProductsResolved, Never]):
    """Finds the products of each line's items, creates the unknown ones and watches them all."""

    lines: tuple[tuple[RequestedItem, ...], ...]  # the items a line accepts, the main one first
