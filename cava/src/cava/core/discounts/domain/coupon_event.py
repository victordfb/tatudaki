from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class CouponEventKind(StrEnum):
    ADDED = "added"
    VERIFIED = "verified"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CouponEvent:
    """One thing someone did to a coupon, never changed or deleted (BR-DSC-14)."""

    coupon_id: UUID
    kind: CouponEventKind
    at: datetime
    by: str
    note: str | None = None

    def __post_init__(self) -> None:
        by = self.by.strip()
        if not by:
            raise ValueError("a coupon event needs to say who did it")
        if self.at.tzinfo is None or self.at.utcoffset() is None:
            raise ValueError(f"a coupon event happened at a naive datetime {self.at.isoformat()}")
        note = None if self.note is None or not self.note.strip() else self.note.strip()
        object.__setattr__(self, "by", by)
        object.__setattr__(self, "note", note)
