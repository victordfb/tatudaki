import dataclasses
from collections.abc import Iterable, Set
from datetime import datetime
from uuid import UUID

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken, ProductRepository
from cava.core.identification.application.ports.review_item_repository import ReviewItemAlreadyClosedError
from cava.core.identification.domain.match_decision import MatchDecision
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, Gtin
from cava.core.identification.domain.review_item import ReviewItem, ReviewItemId
from cava.core.shared_kernel.result import Err, Ok, Result


class InMemoryProductRepository:
    def __init__(self) -> None:
        self._products: dict[ProductId, Product] = {}
        self._owner_by_code: dict[Gtin | BrandedMpn, ProductId] = {}

    def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
        identifiers = product.identifiers
        codes: list[Gtin | BrandedMpn] = [*sorted(identifiers.gtins)]
        if identifiers.mpn is not None:
            codes.append(identifiers.mpn)
        for code in codes:
            if code in self._owner_by_code:
                return Err(CodeAlreadyTaken(code, self._owner_by_code[code]))
        if product.product_id in self._products:
            raise ValueError(f"product {product.product_id.value} was already added")
        self._products[product.product_id] = product
        self._owner_by_code.update(dict.fromkeys(codes, product.product_id))
        return Ok(None)

    def get(self, product_id: ProductId) -> Product | None:
        return self._products.get(product_id)

    def all(self) -> tuple[Product, ...]:
        return tuple(sorted(self._products.values(), key=lambda product: product.product_id.value))

    def find_by_gtin(self, gtin: Gtin) -> Product | None:
        return self._owner_of(gtin)

    def find_by_mpn(self, mpn: BrandedMpn) -> Product | None:
        return self._owner_of(mpn)

    def _owner_of(self, code: Gtin | BrandedMpn) -> Product | None:
        owner = self._owner_by_code.get(code)
        return None if owner is None else self._products[owner]


class InMemoryMatchDecisionRepository:
    def __init__(self) -> None:
        self._decisions: dict[UUID, StoredMatchDecision] = {}

    def get(self, listing_id: UUID) -> StoredMatchDecision | None:
        return self._decisions.get(listing_id)

    def save(self, listing_id: UUID, decision: MatchDecision, decided_at: datetime) -> None:
        self._decisions[listing_id] = StoredMatchDecision(decision, decided_at)


class InMemoryReviewItemRepository:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products
        self._items: dict[ReviewItemId, ReviewItem] = {}

    def get(self, item_id: ReviewItemId) -> ReviewItem | None:
        return self._items.get(item_id)

    def open_item_of(self, listing_id: UUID) -> ReviewItem | None:
        return next((item for item in self.open_items() if item.listing_id == listing_id), None)

    def latest_answered_of(self, listing_id: UUID) -> ReviewItem | None:
        answered = [
            (item.closed_at, item.item_id.value, item)
            for item in self._items.values()
            if item.listing_id == listing_id and item.answer is not None and item.closed_at is not None
        ]
        return max(answered, key=lambda entry: entry[:2])[2] if answered else None

    def open_items(self) -> tuple[ReviewItem, ...]:
        items = (item for item in self._items.values() if item.is_open)
        return tuple(sorted(items, key=lambda item: (item.opened_at, item.item_id.value)))

    def save(self, item: ReviewItem) -> None:
        self._refuse_a_closed(item)
        self._refuse_a_second_open(item)
        self._items[item.item_id] = item

    def save_answer(self, item: ReviewItem, new_product: Product | None = None) -> Result[None, CodeAlreadyTaken]:
        self._refuse_a_closed(item)
        self._refuse_a_second_open(item)
        added = Ok(None) if new_product is None else self._products.add(new_product)
        if isinstance(added, Ok):
            self._items[item.item_id] = item
        return added

    def listings_awaiting_review_over(self, product_ids: Set[ProductId]) -> frozenset[UUID]:
        return frozenset(
            item.listing_id
            for item in self.open_items()
            if any(candidate.product_id in product_ids for candidate in item.candidates)
        )

    def _refuse_a_closed(self, item: ReviewItem) -> None:
        stored = self._items.get(item.item_id)
        if stored is not None and not stored.is_open:
            raise ReviewItemAlreadyClosedError(item.item_id)

    def _refuse_a_second_open(self, item: ReviewItem) -> None:
        current = self.open_item_of(item.listing_id) if item.is_open else None
        if current is not None and current.item_id != item.item_id:
            raise ValueError(f"listing {item.listing_id} already has the open review item {current.item_id.value}")


class InMemoryCollectedListings:
    def __init__(self, open_listings: Iterable[CollectedListing] = ()) -> None:
        self._listings: dict[UUID, CollectedListing] = {}
        self._closed: set[UUID] = set()
        for listing in open_listings:
            self.put(listing)

    def put(self, listing: CollectedListing, *, is_open: bool = True) -> None:
        """Adds the listing, or replaces the one with its id, as a collection run would."""
        self._listings[listing.listing_id] = listing
        if is_open:
            self._closed.discard(listing.listing_id)
        else:
            self._closed.add(listing.listing_id)

    def get(self, listing_id: UUID) -> CollectedListing | None:
        return self._listings.get(listing_id)

    def open_listings(self) -> tuple[CollectedListing, ...]:
        return tuple(self._listings[listing_id] for listing_id in sorted(self._listings.keys() - self._closed))

    def link(self, listing_id: UUID, product_id: ProductId | None) -> None:
        if listing_id not in self._listings:
            raise ValueError(f"listing {listing_id} does not exist")
        self._listings[listing_id] = dataclasses.replace(self._listings[listing_id], product_id=product_id)
