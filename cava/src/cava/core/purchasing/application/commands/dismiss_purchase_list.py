from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class PurchaseListNotFound:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} is not marked to buy"


@dataclass(frozen=True, slots=True)
class AlreadyDismissed:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} was already dismissed"


type DismissPurchaseListError = PurchaseListNotFound | AlreadyDismissed | InvalidPurchaseRequest


@dataclass(frozen=True, slots=True)
class PurchaseListDismissed:
    shopping_list_id: UUID
    reason: str
    dismissed_by: str
    dismissed_at: datetime


@dataclass(frozen=True, slots=True)
class DismissPurchaseList(Command[PurchaseListDismissed, DismissPurchaseListError]):
    """Gives a list up, with a reason (BR-BP-35). It is final; its purchases and deviations stay."""

    shopping_list_id: UUID
    reason: str
    dismissed_by: str
