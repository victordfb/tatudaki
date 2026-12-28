from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ResolvedProduct:
    product_id: UUID
    created: bool


@dataclass(frozen=True, slots=True)
class UnresolvableProduct:
    rejection: Literal["identifier_conflict", "no_usable_identifier", "ambiguous_model"]
    detail: str | None


class ProductResolver(Protocol):
    def resolve(
        self, ean: str | None, mpn: str | None, brand: str | None, model: str | None
    ) -> ResolvedProduct | UnresolvableProduct:
        """Finds the product, or creates it and watches it for collection."""
        ...
