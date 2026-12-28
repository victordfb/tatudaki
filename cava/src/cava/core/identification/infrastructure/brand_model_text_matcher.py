from collections.abc import Iterable, Set

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.review_item import JudgedCodes
from cava.core.identification.domain.text_match import (
    KnownProduct,
    ListingText,
    TextMatch,
    TextMatchPolicy,
    match_by_text,
)


class BrandModelTextMatcher:
    def __init__(self, products: ProductRepository, policy: TextMatchPolicy) -> None:
        self._products = products
        self._policy = policy

    def with_known_products(self) -> BrandModelTextComparison:
        return BrandModelTextComparison(self._products.all(), self._policy)


class BrandModelTextComparison:
    def __init__(self, products: Iterable[Product], policy: TextMatchPolicy) -> None:
        self._products = tuple(KnownProduct.of(product) for product in products)
        self._policy = policy

    def match(self, listing: CollectedListing, rejected: Set[ProductId] = frozenset()) -> TextMatch:
        codes = JudgedCodes.from_texts(listing.gtin, listing.mpn)
        text = ListingText.of(listing.title, listing.brand, listing.model, codes)
        products = (product for product in self._products if product.product_id not in rejected)
        return match_by_text(text, products, self._policy)
