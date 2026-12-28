import pytest

from cava.core.identification.domain.item_resolution import (
    ItemRejection,
    ItemResolution,
    KnownProduct,
    RejectedItem,
    UnknownProduct,
    product_name_of,
    resolve_item,
)
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, MatchDecision, Unmatched
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers

EAN = "4711081234562"
ONE, TWO = ProductId.new(), ProductId.new()
BY_EAN = ProductIdentifiers.from_texts((EAN,))
BY_MPN = ProductIdentifiers.from_texts(brand="AMD", mpn="100-1")
BY_MODEL = ProductIdentifiers.from_texts(brand="AMD", model="Ryzen 5 7600")
BY_EVERYTHING = ProductIdentifiers.from_texts((EAN,), "AMD", "Ryzen 5 7600", "100-1")
CONFLICT = RejectedItem(ItemRejection.IDENTIFIER_CONFLICT, (ONE, TWO))


@pytest.mark.parametrize(
    ("identifiers", "decision", "same_model", "expected"),
    [
        (BY_EAN, Linked(ONE, MatchBasis.EAN), (), KnownProduct(ONE)),
        (BY_MPN, Linked(ONE, MatchBasis.MPN), (), KnownProduct(ONE)),
        (BY_EVERYTHING, Linked(ONE, MatchBasis.EAN), (TWO,), KnownProduct(ONE)),
        (BY_EVERYTHING, Conflict(ONE, TWO), (), CONFLICT),
        (BY_EAN, Unmatched(), (), UnknownProduct()),
        (BY_MPN, Unmatched(), (), UnknownProduct()),
        (BY_EVERYTHING, Unmatched(), (ONE,), UnknownProduct()),  # the model does not speak over an unknown code
        (BY_MODEL, Unmatched(), (ONE,), KnownProduct(ONE)),
        (BY_MODEL, Unmatched(), (ONE, TWO), RejectedItem(ItemRejection.AMBIGUOUS_MODEL, (ONE, TWO))),
        (BY_MODEL, Unmatched(), (), UnknownProduct()),
        (ProductIdentifiers(), Unmatched(), (), RejectedItem(ItemRejection.NO_USABLE_IDENTIFIER)),
    ],
)
def test_what_an_item_is(
    identifiers: ProductIdentifiers,
    decision: MatchDecision,
    same_model: tuple[ProductId, ...],
    expected: ItemResolution,
) -> None:
    assert resolve_item(identifiers, decision, same_model) == expected


@pytest.mark.parametrize(
    ("identifiers", "name"),
    [
        (BY_EVERYTHING, "AMD Ryzen 5 7600"),
        (BY_MPN, "AMD 100-1"),
        (BY_EAN, "EAN 04711081234562"),
        (ProductIdentifiers.from_texts(brand=" AMD ", model=" Ryzen 5 "), "AMD Ryzen 5"),
    ],
)
def test_the_name_of_a_new_product(identifiers: ProductIdentifiers, name: str) -> None:
    assert product_name_of(identifiers) == name


def test_nothing_usable_gives_no_name() -> None:
    with pytest.raises(ValueError, match="without identifiers"):
        product_name_of(ProductIdentifiers())
