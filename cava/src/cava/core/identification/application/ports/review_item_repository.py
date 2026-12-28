from collections.abc import Set
from typing import Protocol
from uuid import UUID

from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.review_item import ReviewItem, ReviewItemId
from cava.core.shared_kernel.result import Result


class ReviewItemAlreadyClosedError(Exception):
    """Someone answered or withdrew the item after it was read; nothing was stored."""

    def __init__(self, item_id: ReviewItemId) -> None:
        super().__init__(f"review item {item_id.value} was closed in the meantime")


class ReviewItemRepository(Protocol):
    """A listing has at most one open item; a second one is refused with an exception.

    A closed item never changes: both saves refuse it with `ReviewItemAlreadyClosedError`.
    """

    def get(self, item_id: ReviewItemId) -> ReviewItem | None: ...

    def open_item_of(self, listing_id: UUID) -> ReviewItem | None: ...

    def latest_answered_of(self, listing_id: UUID) -> ReviewItem | None:
        """What Cava remembers about the listing."""
        ...

    def open_items(self) -> tuple[ReviewItem, ...]:
        """Oldest first, also those of closed listings."""
        ...

    def save(self, item: ReviewItem) -> None:
        """Adds the item, or replaces the one with its id while that is still open."""
        ...

    def save_answer(self, item: ReviewItem, new_product: Product | None = None) -> Result[None, CodeAlreadyTaken]:
        """Stores the item and the product that its answer creates, or nothing when one of the codes has an owner."""
        ...

    def listings_awaiting_review_over(self, product_ids: Set[ProductId]) -> frozenset[UUID]:
        """The listings with an open item that has any of the products among its candidates."""
        ...
