from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class CouponEventView:
    kind: Literal["added", "verified", "failed"]
    at: datetime  # aware, America/Sao_Paulo
    by: str
    note: str | None


@dataclass(frozen=True, slots=True)
class CouponView:
    coupon_id: UUID
    source: str
    seller: str | None
    code: str
    provenance: Literal["manual", "scraped", "account"]
    discount_kind: Literal["percent", "amount", "free_shipping"]
    percent: Decimal | None
    cap: Decimal | None
    amount: Decimal | None
    minimum_amount: Decimal | None
    minimum_base: Literal["eligible_items", "whole_order"] | None
    eligible_product_ids: frozenset[str] | None
    eligibility_known: bool
    stackable: bool | None
    multi_use: bool
    expires_at: datetime | None  # the last instant of use
    is_expired: bool
    cashback_provider: str | None
    verification: Literal["unverified", "verified", "failed"]  # as of now: a lapsed verification shows unverified
    verified_at: datetime | None
    verified_until: datetime | None  # also shown when the verification has lapsed
    added_at: datetime
    origin: str | None  # what supplied it, such as a provider id; None: added by hand
    first_seen_at: datetime | None  # None: never seen by a provider
    last_seen_at: datetime | None
    history: tuple[CouponEventView, ...]  # oldest first


@dataclass(frozen=True, slots=True)
class ListCoupons(Query[tuple[CouponView, ...], Never]):
    """Every stored coupon, expired and failed ones too, by source, seller, code and time added.

    `usable_only` leaves out expired and failed coupons; lapsed and unverified ones stay.
    """

    source: str | None = None
    usable_only: bool = False
