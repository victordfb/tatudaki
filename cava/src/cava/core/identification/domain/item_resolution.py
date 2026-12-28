from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from cava.core.identification.domain.match_decision import Conflict, Linked, MatchDecision, Unmatched
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers


class ItemRejection(StrEnum):
    IDENTIFIER_CONFLICT = "identifier_conflict"
    NO_USABLE_IDENTIFIER = "no_usable_identifier"
    AMBIGUOUS_MODEL = "ambiguous_model"


@dataclass(frozen=True, slots=True)
class KnownProduct:
    product_id: ProductId


@dataclass(frozen=True, slots=True)
class UnknownProduct:
    """No product has the item's identifiers, and they are enough to create one."""


@dataclass(frozen=True, slots=True)
class RejectedItem:
    reason: ItemRejection
    products: tuple[ProductId, ...] = ()  # those it could be: the GTIN's and the MPN's, or those of the model


type ItemResolution = KnownProduct | UnknownProduct | RejectedItem


def resolve_item(
    identifiers: ProductIdentifiers, decision: MatchDecision, same_model: Sequence[ProductId]
) -> ItemResolution:
    """What a requested item is (BR-IDN-11). Brand and model name a product only when the item has no usable code."""
    match decision:
        case Linked(product_id):
            return KnownProduct(product_id)
        case Conflict(gtin_product, mpn_product):
            return RejectedItem(ItemRejection.IDENTIFIER_CONFLICT, (gtin_product, mpn_product))
        case Unmatched():
            pass
    if identifiers.has_code:
        return UnknownProduct()
    if identifiers.model is None:
        return RejectedItem(ItemRejection.NO_USABLE_IDENTIFIER)
    if not same_model:
        return UnknownProduct()
    if len(same_model) == 1:
        return KnownProduct(same_model[0])
    return RejectedItem(ItemRejection.AMBIGUOUS_MODEL, tuple(same_model))


def product_name_of(identifiers: ProductIdentifiers) -> str:
    """Brand and model, else brand and MPN, else the EAN."""
    if identifiers.model is not None:
        return f"{identifiers.model.brand.text.strip()} {identifiers.model.model.text.strip()}"
    if identifiers.mpn is not None:
        return f"{identifiers.mpn.brand.text.strip()} {identifiers.mpn.mpn.text.strip()}"
    if identifiers.gtins:
        return f"EAN {min(identifiers.gtins).value}"
    raise ValueError("a product cannot be named without identifiers")
