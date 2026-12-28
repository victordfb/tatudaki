from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class QuoteListCannotBeBought:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} is a quote and cannot be bought"


@dataclass(frozen=True, slots=True)
class ListHasNoPlan:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} has no plan yet"


type MarkListToBuyError = (
    ListNotFound | QuoteListCannotBeBought | ListHasNoPlan | ListDismissed | InvalidPurchaseRequest
)


@dataclass(frozen=True, slots=True)
class ListMarkedToBuy:
    shopping_list_id: UUID
    plan_id: UUID  # the list's current plan
    plan_version: int
    marked_at: datetime
    marked_by: str
    frozen: bool
    origin: str  # "desktop": never published to the store (Q16)


@dataclass(frozen=True, slots=True)
class MarkListToBuy(Command[ListMarkedToBuy, MarkListToBuyError]):
    """Marks a saved list "para comprar": from now on its purchases can be recorded (BR-BP-32). Marking it again
    changes nothing."""

    shopping_list_id: UUID
    marked_by: str
