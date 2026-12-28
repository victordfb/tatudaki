import uuid

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.text_match import TextCandidate, TextMatch, TextMatchPolicy
from cava.core.identification.infrastructure.brand_model_text_matcher import BrandModelTextMatcher
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository

EAN, OTHER_EAN = "0730143314442", "4006381333931"


def an_ssd(size: str, *gtins: str) -> Product:
    return Product(ProductId.new(), "SSD", ProductIdentifiers.from_texts(gtins, "WD", f"SN770 {size}"))


def a_listing(title: str = "SSD 1TB", gtin: str | None = None) -> CollectedListing:
    return CollectedListing(uuid.uuid7(), gtin, "wd", "SN770", title=title)


def test_the_title_brand_model_and_codes_of_the_listing_are_compared() -> None:
    products, one, two = InMemoryProductRepository(), an_ssd("1TB", EAN), an_ssd("2TB")
    products.add(one)
    products.add(two)
    known = BrandModelTextMatcher(products, TextMatchPolicy()).with_known_products()
    linked, close = TextCandidate(one.product_id, 100), TextCandidate(two.product_id, 75)

    assert known.match(a_listing()) == TextMatch(linked, (linked, close))
    assert known.match(a_listing(gtin=OTHER_EAN)) == TextMatch(None, (linked, close))
    assert known.match(a_listing("Cadeira")) == TextMatch()


def test_a_rejected_product_counts_as_unknown() -> None:
    products, one, two = InMemoryProductRepository(), an_ssd("1TB"), an_ssd("2TB")
    products.add(one)
    products.add(two)
    known = BrandModelTextMatcher(products, TextMatchPolicy()).with_known_products()

    assert known.match(a_listing(), {one.product_id}) == TextMatch(None, (TextCandidate(two.product_id, 75),))
    assert known.match(a_listing(), {one.product_id, two.product_id}) == TextMatch()


def test_a_twin_that_was_rejected_does_not_prevent_the_link() -> None:
    products, one, twin = InMemoryProductRepository(), an_ssd("1TB"), an_ssd("1TB")
    products.add(one)
    products.add(twin)
    known = BrandModelTextMatcher(products, TextMatchPolicy()).with_known_products()

    assert known.match(a_listing()).linked is None
    assert known.match(a_listing(), {twin.product_id}).linked == TextCandidate(one.product_id, 100)


def test_the_policy_and_the_products_of_each_run_are_used() -> None:
    products, one = InMemoryProductRepository(), an_ssd("2TB")
    matcher = BrandModelTextMatcher(products, TextMatchPolicy(candidate_from=76))
    earlier = matcher.with_known_products()
    products.add(one)

    assert earlier.match(a_listing("SSD 2TB")) == TextMatch()
    assert matcher.with_known_products().match(a_listing("SSD 2TB")).linked is not None
    assert matcher.with_known_products().match(a_listing("SSD 1TB")) == TextMatch()
