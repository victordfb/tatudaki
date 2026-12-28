from dataclasses import dataclass
from enum import StrEnum

from cava.core.identification.domain.product import ProductId


class MatchBasis(StrEnum):
    EAN = "EAN"
    MPN = "MPN"
    TEXT = "TEXT"
    ANSWER = "ANSWER"  # a person's, to a review item


@dataclass(frozen=True, slots=True)
class Linked:
    product_id: ProductId
    basis: MatchBasis


@dataclass(frozen=True, slots=True)
class Conflict:
    """The codes point to two different products, so neither is chosen (BR-IDN-5)."""

    gtin_product: ProductId
    mpn_product: ProductId

    def __post_init__(self) -> None:
        if self.gtin_product == self.mpn_product:
            raise ValueError(f"both codes point to product {self.gtin_product.value}, which is no conflict")


@dataclass(frozen=True, slots=True)
class Unmatched:
    pass


@dataclass(frozen=True, slots=True)
class Doubtful:
    """A person must decide, for a reason other than a conflict; the review item says what is asked (BR-IDN-9)."""


@dataclass(frozen=True, slots=True)
class Ignored:
    """A bundle or kit, or a listing that a person set aside; nothing is asked about it (BR-IDN-7)."""


type MatchDecision = Linked | Conflict | Unmatched | Doubtful | Ignored


def decide_match(gtin_owner: ProductId | None, mpn_owner: ProductId | None) -> Linked | Conflict | Unmatched:
    """GTIN first, then brand and MPN (BR-IDN-4); a GTIN that no product has does not block the MPN."""
    if gtin_owner is not None and mpn_owner is not None and gtin_owner != mpn_owner:
        return Conflict(gtin_owner, mpn_owner)
    if gtin_owner is not None:
        return Linked(gtin_owner, MatchBasis.EAN)
    if mpn_owner is not None:
        return Linked(mpn_owner, MatchBasis.MPN)
    return Unmatched()
