import pytest

from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, BrandModel, ProductIdentifiers


def test_a_product_needs_only_a_name() -> None:
    product = Product(ProductId.new(), "Pasta térmica")

    assert product.identifiers == ProductIdentifiers()


@pytest.mark.parametrize("name", ["", "  ", "\n\t"])
def test_a_blank_name_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="blank name"):
        Product(ProductId.new(), name)


def test_a_product_has_several_gtins_and_one_brand_for_its_mpn_and_model() -> None:
    codes = ProductIdentifiers.from_texts(("0730143314442", "4006381333931"), "AMD", "Ryzen 5 7600", "100-1")
    product = Product(ProductId.new(), "Ryzen", codes)

    assert len(product.identifiers.gtins) == 2
    assert product.identifiers.mpn is not None
    assert product.identifiers.model is not None
    assert product.identifiers.mpn.brand == product.identifiers.model.brand


def test_a_product_cannot_have_two_brands() -> None:
    with pytest.raises(ValueError, match="same brand"):
        Product(
            ProductId.new(),
            "Ryzen",
            ProductIdentifiers(mpn=BrandedMpn.parse("AMD", "1"), model=BrandModel.parse("Intel", "2")),
        )


def test_new_ids_are_unique_and_sort_by_creation() -> None:
    ids = [ProductId.new().value for _ in range(50)]

    assert len(set(ids)) == 50
    assert ids == sorted(ids)
    assert {value.version for value in ids} == {7}
