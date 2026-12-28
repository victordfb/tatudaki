from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from cava.core.discounts.domain.coupon_event import CouponEvent, CouponEventKind
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

VERIFICATION_WINDOW = timedelta(days=7)


@dataclass(frozen=True, slots=True, order=True)
class CouponId:
    value: UUID

    @classmethod
    def new(cls) -> CouponId:
        return cls(uuid4())


@dataclass(frozen=True, slots=True, order=True)
class CouponCode:
    """Checkouts read codes case-insensitively, so a code is kept stripped and upper-cased."""

    value: str

    def __post_init__(self) -> None:
        normalized_value = self.value.strip().upper()
        if not normalized_value:
            raise ValueError("a coupon code cannot be blank")
        if any(character.isspace() for character in normalized_value):
            raise ValueError(f"a coupon code cannot contain whitespace, got {self.value!r}")
        object.__setattr__(self, "value", normalized_value)


class CouponProvenance(StrEnum):
    MANUAL = "manual"
    SCRAPED = "scraped"
    ACCOUNT = "account"  # read with a logged-in profile (BR-DSC-13)


class CouponVerificationState(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"


class MinimumBase(StrEnum):
    ELIGIBLE_ITEMS = "eligible_items"
    WHOLE_ORDER = "whole_order"


@dataclass(frozen=True, slots=True)
class PercentDiscount:
    percent: Decimal
    cap: Money | None = None  # None: uncapped

    def __post_init__(self) -> None:
        if type(self.percent) is not Decimal:
            raise TypeError(f"a percent coupon needs a Decimal percent, got {type(self.percent).__name__}")
        if not Decimal(0) < self.percent < Decimal(100):
            raise ValueError(f"a percent coupon must be between 0 and 100 percent, got {self.percent}")
        if self.cap is not None and not self.cap.is_positive():
            raise ValueError(f"a percent coupon cap must be positive, got {self.cap}")


@dataclass(frozen=True, slots=True)
class AmountDiscount:
    amount: Money

    def __post_init__(self) -> None:
        if not self.amount.is_positive():
            raise ValueError(f"a fixed coupon amount must be positive, got {self.amount}")


@dataclass(frozen=True, slots=True)
class FreeShippingDiscount:
    """Waives the shipping of the order it is used on."""


type CouponDiscount = PercentDiscount | AmountDiscount | FreeShippingDiscount


@dataclass(frozen=True, slots=True)
class CouponMinimum:
    """A minimum purchase, always on an explicit base."""

    amount: Money
    base: MinimumBase

    def __post_init__(self) -> None:
        if not self.amount.is_positive():
            raise ValueError(f"a coupon minimum must be positive, got {self.amount}")


@dataclass(frozen=True, slots=True)
class CouponIsExpired:
    coupon_id: CouponId
    expired_at: datetime


class CouponUseOutcome(StrEnum):
    VERIFIED = "verified"
    ALREADY_VERIFIED_LATER = "already_verified_later"
    SUPERSEDED = "superseded"


@dataclass(frozen=True, slots=True)
class CouponUse:
    """What a purchase did to a coupon; the event is set only when the coupon changed."""

    outcome: CouponUseOutcome
    coupon: Coupon
    event: CouponEvent | None = None


@dataclass(frozen=True, slots=True)
class Coupon:
    """A coupon someone gave to Cava, with how it got here and whether it worked (BR-DSC-1, BR-DSC-4)."""

    coupon_id: CouponId
    source: str
    code: CouponCode
    discount: CouponDiscount
    added_at: datetime
    seller: str | None = None  # None: the source itself sells
    minimum: CouponMinimum | None = None
    eligible_product_ids: frozenset[str] | None = None  # None: every item of the order is eligible
    eligibility_known: bool = True
    stackable: bool | None = None  # None: unknown
    multi_use: bool = False
    expires_at: datetime | None = None  # the last instant the coupon is usable; None: no known expiry
    cashback_provider: str | None = None
    provenance: CouponProvenance = CouponProvenance.MANUAL
    verification: CouponVerificationState = CouponVerificationState.UNVERIFIED
    verified_at: datetime | None = None
    origin: str | None = None  # what supplied it, such as a provider id; None: someone typed it in
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("a coupon needs a source")
        if self.seller is not None and not self.seller.strip():
            raise ValueError("a coupon seller cannot be blank; use None when the source sells the item")
        if self.eligible_product_ids is not None:
            if not self.eligible_product_ids:
                raise ValueError(f"coupon {self.code.value} has an empty set of eligible products")
            if any(not product_id.strip() for product_id in self.eligible_product_ids):
                raise ValueError(f"coupon {self.code.value} has a blank eligible product id")
            object.__setattr__(self, "eligible_product_ids", frozenset(self.eligible_product_ids))
        for name, instant in (("expiry", self.expires_at), ("added time", self.added_at)):
            if instant is not None and (instant.tzinfo is None or instant.utcoffset() is None):
                raise ValueError(f"coupon {self.code.value} has a naive {name} {instant.isoformat()}")
        if self.cashback_provider is not None and not self.cashback_provider.strip():
            raise ValueError(f"coupon {self.code.value} has a blank cashback provider")
        if self.verification is CouponVerificationState.VERIFIED and self.verified_at is None:
            raise ValueError(f"coupon {self.code.value} is verified without a verification time")
        if self.origin is not None and not self.origin.strip():
            raise ValueError(f"coupon {self.code.value} has a blank origin")
        if (self.first_seen_at is None) != (self.last_seen_at is None):
            raise ValueError(f"coupon {self.code.value} has only one of its first and last seen times")
        if self.first_seen_at is not None and self.last_seen_at is not None:
            for name, instant in (("first seen time", self.first_seen_at), ("last seen time", self.last_seen_at)):
                if instant.tzinfo is None or instant.utcoffset() is None:
                    raise ValueError(f"coupon {self.code.value} has a naive {name} {instant.isoformat()}")
            if self.last_seen_at < self.first_seen_at:
                raise ValueError(f"coupon {self.code.value} was last seen before it was first seen")

    @classmethod
    def add(
        cls,
        *,
        source: str,
        code: CouponCode,
        discount: CouponDiscount,
        now: datetime,
        by: str,
        provenance: CouponProvenance = CouponProvenance.MANUAL,
        seller: str | None = None,
        minimum: CouponMinimum | None = None,
        eligible_product_ids: frozenset[str] | None = None,
        eligibility_known: bool = True,
        stackable: bool | None = None,
        multi_use: bool = False,
        expires_at: datetime | None = None,
        cashback_provider: str | None = None,
        origin: str | None = None,
        seen_at: datetime | None = None,
    ) -> tuple[Coupon, CouponEvent]:
        """A new coupon starts unverified whatever its provenance (BR-DSC-4), with its first history event."""
        coupon = cls(
            coupon_id=CouponId.new(),
            source=source.strip(),
            code=code,
            discount=discount,
            added_at=now,
            seller=None if seller is None else seller.strip(),
            minimum=minimum,
            eligible_product_ids=eligible_product_ids,
            eligibility_known=eligibility_known,
            stackable=stackable,
            multi_use=multi_use,
            expires_at=expires_at,
            cashback_provider=None if cashback_provider is None else cashback_provider.strip(),
            provenance=provenance,
            origin=None if origin is None else origin.strip(),
            first_seen_at=seen_at,
            last_seen_at=seen_at,
        )
        return coupon, CouponEvent(coupon.coupon_id.value, CouponEventKind.ADDED, now, by)

    @property
    def verified_until(self) -> datetime | None:
        """The last instant a verification counts as recent; None while the coupon is not in the verified state."""
        if self.verification is not CouponVerificationState.VERIFIED or self.verified_at is None:
            return None
        return self.verified_at + VERIFICATION_WINDOW

    def verification_at(self, instant: datetime) -> CouponVerificationState:
        """A verification lapses after its window: it is then unverified. A failure never lapses."""
        match self.verification:
            case CouponVerificationState.FAILED:
                return CouponVerificationState.FAILED
            case CouponVerificationState.UNVERIFIED:
                return CouponVerificationState.UNVERIFIED
            case CouponVerificationState.VERIFIED:
                verified_until = self.verified_until
                if verified_until is not None and instant <= verified_until:
                    return CouponVerificationState.VERIFIED
                return CouponVerificationState.UNVERIFIED

    def is_expired_at(self, instant: datetime) -> bool:
        """Expiry is inclusive: the coupon is usable through its last instant."""
        return self.expires_at is not None and instant > self.expires_at

    def seen_again(self, at: datetime) -> Coupon:
        """Only the last seen time moves, and never back; terms, verification and history are untouched."""
        if self.first_seen_at is None or self.last_seen_at is None:
            return replace(self, first_seen_at=at, last_seen_at=at)
        return replace(self, last_seen_at=max(self.last_seen_at, at))

    def verify(self, by: str, now: datetime) -> Result[tuple[Coupon, CouponEvent], CouponIsExpired]:
        if self.expires_at is not None and self.is_expired_at(now):
            return Err(CouponIsExpired(self.coupon_id, self.expires_at))
        event = CouponEvent(self.coupon_id.value, CouponEventKind.VERIFIED, now, by)
        verified = replace(self, verification=CouponVerificationState.VERIFIED, verified_at=now)
        return Ok((verified, event))

    def verify_by_use(
        self, by: str, used_at: datetime, last_failure_at: datetime | None, note: str | None = None
    ) -> Result[CouponUse, CouponIsExpired]:
        """A purchase placed at `used_at` proves the code worked then (BR-DSC-4). It never moves a verification back
        and never undoes a failure noted after the purchase."""
        if self.is_expired_at(used_at):
            assert self.expires_at is not None
            return Err(CouponIsExpired(self.coupon_id, self.expires_at))
        if last_failure_at is not None and last_failure_at > used_at:
            return Ok(CouponUse(CouponUseOutcome.SUPERSEDED, self))
        if (
            self.verification is CouponVerificationState.VERIFIED
            and self.verified_at is not None
            and self.verified_at >= used_at
        ):
            return Ok(CouponUse(CouponUseOutcome.ALREADY_VERIFIED_LATER, self))
        event = CouponEvent(self.coupon_id.value, CouponEventKind.VERIFIED, used_at, by, note)
        verified = replace(self, verification=CouponVerificationState.VERIFIED, verified_at=used_at)
        return Ok(CouponUse(CouponUseOutcome.VERIFIED, verified, event))

    def mark_failed(self, by: str, now: datetime, note: str | None = None) -> tuple[Coupon, CouponEvent]:
        event = CouponEvent(self.coupon_id.value, CouponEventKind.FAILED, now, by, note)
        return replace(self, verification=CouponVerificationState.FAILED), event
