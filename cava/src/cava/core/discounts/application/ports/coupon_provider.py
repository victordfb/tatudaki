from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class ScrapedPercent:
    percent: Decimal
    cap: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ScrapedAmount:
    amount: Decimal


@dataclass(frozen=True, slots=True)
class ScrapedFreeShipping:
    pass


type ScrapedDiscount = ScrapedPercent | ScrapedAmount | ScrapedFreeShipping


@dataclass(frozen=True, slots=True)
class ScrapedCoupon:
    """A coupon as a provider read it; plain values, so providers never touch the discounts domain."""

    code: str
    discount: ScrapedDiscount
    terms: str  # the card's own text, for the person who verifies the coupon
    minimum_amount: Decimal | None = None
    scoped: bool = False  # limited to a category or to products
    expires_on: date | None = None  # the last day of use, in America/Sao_Paulo
    seller: str | None = None


@dataclass(frozen=True, slots=True)
class CouponProviderFailure:
    """Why a provider could not be read; the detail never holds page content."""

    kind: str
    detail: str


@dataclass(frozen=True, slots=True)
class CouponProviderInfo:
    provider_id: str
    source: str  # exactly the source name that order groups use, such as "Pichau"


@dataclass(frozen=True, slots=True)
class CouponsRead:
    coupons: tuple[ScrapedCoupon, ...]
    unreadable: int = 0  # cards the provider skipped because it could not read them


class CouponProvider(Protocol):
    def fetch(self) -> Result[CouponsRead, CouponProviderFailure]: ...


class CouponProviders(Protocol):
    def providers(self) -> tuple[CouponProviderInfo, ...]:
        """Every registered provider, in registration order."""
        ...

    def open(self, provider_id: str) -> AbstractContextManager[CouponProvider]:
        """The provider for one run; leaving the context releases what it holds, such as a browser."""
        ...
