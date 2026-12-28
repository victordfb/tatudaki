import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum


class PurchaseListStatus(StrEnum):
    TO_BUY = "to_buy"
    DISMISSED = "dismissed"


class PurchaseListOrigin(StrEnum):
    """Where the list came from; a desktop list is never published to the store (Q16, Q51 D2)."""

    DESKTOP = "desktop"


@dataclass(frozen=True, slots=True)
class PurchaseList:
    """A saved shopping list that a person marked "para comprar" (BR-BP-32 to BR-BP-35).

    The first recorded purchase freezes it; a dismissal is final (Q51 D9, D11).
    """

    shopping_list_id: uuid.UUID
    status: PurchaseListStatus
    origin: PurchaseListOrigin
    marked_at: datetime
    marked_by: str
    frozen_at: datetime | None = None
    dismissed_at: datetime | None = None
    dismissed_by: str | None = None
    dismissal_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.marked_by.strip():
            raise ValueError("a purchase list needs to say who marked it")
        for name, instant in (
            ("marked", self.marked_at),
            ("frozen", self.frozen_at),
            ("dismissed", self.dismissed_at),
        ):
            if instant is not None and (instant.tzinfo is None or instant.utcoffset() is None):
                raise ValueError(f"the purchase list was {name} at a naive datetime {instant.isoformat()}")
        dismissal = (self.dismissed_at, self.dismissed_by, self.dismissal_reason)
        has_dismissal = all(value is not None for value in dismissal)
        if self.is_dismissed != has_dismissal or (not self.is_dismissed and any(v is not None for v in dismissal)):
            raise ValueError("a purchase list has a dismissal time, person and reason exactly when it is dismissed")

    @classmethod
    def mark(cls, shopping_list_id: uuid.UUID, by: str, at: datetime) -> PurchaseList:
        return cls(shopping_list_id, PurchaseListStatus.TO_BUY, PurchaseListOrigin.DESKTOP, at, by.strip())

    @property
    def is_frozen(self) -> bool:
        return self.frozen_at is not None

    @property
    def is_dismissed(self) -> bool:
        return self.status is PurchaseListStatus.DISMISSED

    @property
    def automatically_replannable(self) -> bool:
        return self.status is PurchaseListStatus.TO_BUY and not self.is_frozen

    def freeze(self, at: datetime) -> PurchaseList:
        """The first record freezes the list and it never loses it: a later one keeps the first time."""
        if self.frozen_at is not None:
            return self
        return replace(self, frozen_at=at)

    def dismiss(self, reason: str, by: str, at: datetime) -> PurchaseList:
        return replace(
            self,
            status=PurchaseListStatus.DISMISSED,
            dismissed_at=at,
            dismissed_by=by.strip(),
            dismissal_reason=reason.strip(),
        )
