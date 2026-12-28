from dataclasses import dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money


class InvalidCashbackRuleError(ValueError):
    """A rule whose terms break an invariant (BR-DSC-11)."""


class CashbackKind(StrEnum):
    PORTAL = "portal"
    SOURCE_PROGRAM = "source_program"


class CashbackOrigin(StrEnum):
    MANUAL = "manual"
    PORTAL = "portal"


@dataclass(frozen=True, slots=True)
class CashbackRuleId:
    value: UUID

    @classmethod
    def new(cls) -> CashbackRuleId:
        return cls(uuid4())


def canonical_provider(provider: str) -> str:
    return " ".join(provider.split())


def provider_key(provider: str) -> str:
    """Providers are compared trimmed and case-insensitive (D9)."""
    return canonical_provider(provider).casefold()


def end_of_day(day: date) -> datetime:
    """The last valid day is valid until its end in São Paulo, inclusive (D7)."""
    return datetime.combine(day, time.max, tzinfo=BUSINESS_TIME_ZONE)


@dataclass(frozen=True, slots=True)
class CashbackRule:
    """One version of one provider's cashback rate at one source (BR-DSC-11, BR-DSC-14).

    A version is never changed or deleted; a new one closes the current one by setting `ended_at`.
    """

    rule_id: CashbackRuleId
    source: str
    provider: str
    kind: CashbackKind
    percent: Decimal
    origin: CashbackOrigin
    version: int
    created_at: datetime
    cap: Money | None = None
    minimum: Money | None = None
    valid_until: datetime | None = None  # aware; the end of the last valid day
    void_with_outside_coupons: bool = False
    ended_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise InvalidCashbackRuleError("a cashback rule needs a source")
        if not self.provider.strip():
            raise InvalidCashbackRuleError("a cashback rule needs a provider")
        if type(self.percent) is not Decimal:
            raise InvalidCashbackRuleError(f"the percent needs a Decimal, got {type(self.percent).__name__}")
        if not self.percent.is_finite() or not Decimal(0) < self.percent < Decimal(100):
            raise InvalidCashbackRuleError(f"the percent must be between 0 and 100, got {self.percent}")
        if self.cap is not None and not self.cap.is_positive():
            raise InvalidCashbackRuleError(f"the cap must be positive, got {self.cap}")
        if self.minimum is not None and not self.minimum.is_positive():
            raise InvalidCashbackRuleError(f"the minimum order must be positive, got {self.minimum}")
        if self.version < 1:
            raise InvalidCashbackRuleError(f"a version starts at 1, got {self.version}")
        for name, instant in (("created_at", self.created_at), ("valid_until", self.valid_until)):
            if instant is not None and (instant.tzinfo is None or instant.utcoffset() is None):
                raise InvalidCashbackRuleError(f"{name} is a naive datetime")
        if self.kind is CashbackKind.SOURCE_PROGRAM and provider_key(self.provider) != provider_key(self.source):
            raise InvalidCashbackRuleError("a source program rule needs its provider to be the source")

    @property
    def is_current(self) -> bool:
        return self.ended_at is None

    @property
    def provider_key(self) -> str:
        return provider_key(self.provider)

    def terms_equal(self, other: CashbackRule) -> bool:
        return (
            self.source == other.source
            and self.provider_key == other.provider_key
            and self.kind is other.kind
            and self.percent == other.percent
            and self.cap == other.cap
            and self.minimum == other.minimum
            and self.valid_until == other.valid_until
            and self.void_with_outside_coupons == other.void_with_outside_coupons
        )

    def ended(self, at: datetime) -> CashbackRule:
        return replace(self, ended_at=at)
