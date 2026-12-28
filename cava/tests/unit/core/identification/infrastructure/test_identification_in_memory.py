import uuid
from datetime import UTC, datetime, timedelta

import pytest

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, Unmatched
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import (
    BrandedMpn,
    BrandModel,
    CodeText,
    Gtin,
    ProductIdentifiers,
)
from cava.core.identification.infrastructure.in_memory import (
    InMemoryCollectedListings,
    InMemoryMatchDecisionRepository,
    InMemoryProductRepository,
)
from cava.core.shared_kernel.result import Err, Ok

EAN, OTHER_EAN = Gtin("00730143314442"), Gtin("04006381333931")
MPN = BrandedMpn(CodeText("AMD"), CodeText("100-1"))
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)


def a_product(*gtins: str, brand: str | None = None, mpn: str | None = None) -> Product:
    return Product(ProductId.new(), "Part", ProductIdentifiers.from_texts(gtins, brand, mpn=mpn))


def test_a_product_is_found_by_id_and_by_each_code() -> None:
    products, product = InMemoryProductRepository(), a_product(EAN.value, OTHER_EAN.value, brand="amd", mpn="1001")
    assert products.find_by_gtin(EAN) is None

    assert products.add(product) == Ok(None)

    assert products.get(product.product_id) == product
    assert products.find_by_gtin(EAN) == products.find_by_gtin(OTHER_EAN) == product
    assert products.find_by_mpn(MPN) == product
    assert products.get(ProductId.new()) is None


def test_a_taken_gtin_refuses_the_whole_product() -> None:
    products, owner = InMemoryProductRepository(), a_product(EAN.value)
    products.add(owner)
    second = a_product("730143314442", OTHER_EAN.value, brand="AMD", mpn="100-1")

    assert products.add(second) == Err(CodeAlreadyTaken(EAN, owner.product_id))

    assert products.get(second.product_id) is None
    assert products.find_by_gtin(OTHER_EAN) is None
    assert products.find_by_mpn(MPN) is None


def test_a_taken_mpn_refuses_the_product_only_under_the_same_brand() -> None:
    products, owner = InMemoryProductRepository(), a_product(brand="AMD", mpn="100-1")
    products.add(owner)

    assert products.add(a_product(OTHER_EAN.value, brand="amd", mpn="1001")) == Err(
        CodeAlreadyTaken(MPN, owner.product_id)
    )
    assert products.find_by_gtin(OTHER_EAN) is None
    assert products.add(a_product(brand="Intel", mpn="100-1")) == Ok(None)


def test_products_without_codes_never_clash_but_an_id_is_used_once() -> None:
    products, product = InMemoryProductRepository(), a_product()

    assert products.add(product) == products.add(a_product()) == Ok(None)
    with pytest.raises(ValueError, match="already added"):
        products.add(product)


def test_the_latest_decision_replaces_the_earlier_one() -> None:
    decisions, listing_id = InMemoryMatchDecisionRepository(), uuid.uuid7()
    assert decisions.get(listing_id) is None
    linked = Linked(ProductId.new(), MatchBasis.EAN)

    decisions.save(listing_id, linked, NOW)
    decisions.save(listing_id, Unmatched(), NOW + timedelta(hours=1))

    assert decisions.get(listing_id) == StoredMatchDecision(Unmatched(), NOW + timedelta(hours=1))


def test_only_open_listings_are_listed_oldest_first() -> None:
    first, closed, second = (CollectedListing(uuid.uuid7()) for _ in range(3))
    listings = InMemoryCollectedListings([second, first])
    listings.put(closed, is_open=False)

    assert listings.open_listings() == (first, second)
    assert listings.get(closed.listing_id) == closed
    listings.put(closed)
    assert listings.open_listings() == (first, closed, second)


def test_an_unknown_listing_cannot_be_linked() -> None:
    with pytest.raises(ValueError, match="does not exist"):
        InMemoryCollectedListings().link(uuid.uuid7(), None)


def test_the_listings_in_conflict_over_a_product_name_it_by_either_code() -> None:
    decisions = InMemoryMatchDecisionRepository()
    one, two, three = (ProductId.new() for _ in range(3))
    by_gtin, by_mpn, solved, linked, unmatched = (uuid.uuid7() for _ in range(5))
    decisions.save(by_gtin, Conflict(one, two), NOW)
    decisions.save(by_mpn, Conflict(three, one), NOW)
    decisions.save(solved, Conflict(one, two), NOW)
    decisions.save(solved, Linked(one, MatchBasis.EAN), NOW)
    decisions.save(linked, Linked(one, MatchBasis.EAN), NOW)
    decisions.save(unmatched, Unmatched(), NOW)

    assert decisions.listings_in_conflict_over({one}) == {by_gtin, by_mpn}
    assert decisions.listings_in_conflict_over({two}) == {by_gtin}
    assert decisions.listings_in_conflict_over({one, two, three}) == {by_gtin, by_mpn}
    assert decisions.listings_in_conflict_over({ProductId.new()}) == set()
    assert decisions.listings_in_conflict_over(set()) == set()


def a_model_product(brand: str, model: str, *gtins: str) -> Product:
    return Product(ProductId.new(), f"{brand} {model}", ProductIdentifiers.from_texts(gtins, brand, model))


def test_every_product_of_a_brand_and_model_is_found_oldest_first() -> None:
    products = InMemoryProductRepository()
    model = BrandModel.parse("asus", "rtx-4070 super.dual")
    assert model is not None
    first, second = (a_model_product("Asus", "RTX 4070 Super Dual", ean) for ean in (EAN.value, OTHER_EAN.value))
    assert products.find_by_model(model) == ()

    for product in (
        second,
        a_model_product("Asus", "RTX 4070 Super"),
        a_model_product("Galax", "RTX 4070 Super Dual"),
        a_product(brand="Asus", mpn="RTX 4070 Super Dual"),
        first,
    ):
        assert products.add(product) == Ok(None)

    assert products.find_by_model(model) == (first, second)
