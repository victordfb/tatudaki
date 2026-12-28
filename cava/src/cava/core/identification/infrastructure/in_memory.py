import dataclasses
from collections.abc import Iterable, Set
from datetime import datetime
from uuid import UUID

from cava.core.identification.application.ports.collected_listings import CollectedListing
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.match_decision import Conflict, MatchDecision
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, BrandModel, Gtin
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

    def find_by_gtin(self, gtin: Gtin) -> Product | None:
        return self._owner_of(gtin)

    def find_by_mpn(self, mpn: BrandedMpn) -> Product | None:
        return self._owner_of(mpn)

    def find_by_model(self, model: BrandModel) -> tuple[Product, ...]:
        same_model = (product for product in self._products.values() if product.identifiers.model == model)
        return tuple(sorted(same_model, key=lambda product: product.product_id.value))  # uuid7 ids sort by creation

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

    def listings_in_conflict_over(self, product_ids: Set[ProductId]) -> frozenset[UUID]:
        return frozenset(
            listing_id
            for listing_id, stored in self._decisions.items()
            if isinstance(stored.decision, Conflict)
            and not product_ids.isdisjoint({stored.decision.gtin_product, stored.decision.mpn_product})
        )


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
