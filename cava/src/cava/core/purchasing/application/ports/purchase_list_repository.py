import uuid
from typing import Protocol

from cava.core.purchasing.domain.purchase_list import PurchaseList


class PurchaseListRepository(Protocol):
    def add(self, purchase_list: PurchaseList) -> None: ...

    def get(self, shopping_list_id: uuid.UUID) -> PurchaseList | None: ...

    def save(self, purchase_list: PurchaseList) -> None:
        """Writes the new state of a stored list; a frozen time is never lost and a dismissal never undone."""
        ...

    def list_open(self) -> tuple[PurchaseList, ...]:
        """Those still to buy, frozen or not, oldest marked first."""
        ...

    def list_all(self) -> tuple[PurchaseList, ...]:
        """Dismissed lists too, oldest marked first."""
        ...
