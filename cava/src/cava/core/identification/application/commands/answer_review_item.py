from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.identification.application.commands.identify_product import ListingIdentification
from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never identification-domain types.


@dataclass(frozen=True, slots=True)
class ReviewItemNotFound:
    item_id: UUID

    @property
    def message(self) -> str:
        return f"review item {self.item_id} does not exist"


@dataclass(frozen=True, slots=True)
class ReviewItemClosed:
    item_id: UUID

    @property
    def message(self) -> str:
        return f"review item {self.item_id} is already closed"


@dataclass(frozen=True, slots=True)
class ReviewItemOutdated:
    """The person judged codes that the listing no longer has; the next `IdentifyProduct` updates the item."""

    item_id: UUID

    @property
    def message(self) -> str:
        return f"the codes of the listing changed after review item {self.item_id} was shown"


@dataclass(frozen=True, slots=True)
class ProductNotFound:
    product_id: UUID

    @property
    def message(self) -> str:
        return f"product {self.product_id} does not exist"


@dataclass(frozen=True, slots=True)
class InvalidReviewAnswer:
    reason: str

    @property
    def message(self) -> str:
        return self.reason


type AnswerReviewItemError = (
    ReviewItemNotFound | ReviewItemClosed | ReviewItemOutdated | ProductNotFound | InvalidReviewAnswer
)


@dataclass(frozen=True, slots=True)
class AnswerReviewItem(Command[ListingIdentification, AnswerReviewItemError]):
    """Decides a listing, now and in later runs, until its codes change.

    "same": it is `product_id`, any known product. "different": it is none of the candidates.
    "new": it is a product that Cava does not know yet, which is created. "ignore": never ask about it.
    """

    item_id: UUID
    answer: Literal["same", "different", "new", "ignore"]
    product_id: UUID | None = None  # only with "same"
