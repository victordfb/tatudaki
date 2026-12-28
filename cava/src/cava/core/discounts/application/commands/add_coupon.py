from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class InvalidCoupon:
    reason: str

    @property
    def message(self) -> str:
        return self.reason


@dataclass(frozen=True, slots=True)
class CouponAlreadyExists:
    coupon_id: UUID

    @property
    def message(self) -> str:
        return f"coupon {self.coupon_id} is already stored and has not expired"


type AddCouponError = InvalidCoupon | CouponAlreadyExists


@dataclass(frozen=True, slots=True, kw_only=True)
class AddCoupon(Command[UUID, AddCouponError]):
    """Stores a coupon someone typed in, unverified, and returns its id.

    The discount is a percent (with an optional `cap`), a fixed `amount` or free shipping. Without `discount_kind`,
    exactly one of `percent` and `amount` selects it. `seller` is the seller's public name, exactly as the order
    group of an offer spells it; None means the source itself sells. `expires_on` is the last day of use, in
    America/Sao_Paulo. A minimum always comes with its base.
    """

    source: str
    code: str
    recorded_by: str
    discount_kind: Literal["percent", "amount", "free_shipping"] | None = None
    percent: Decimal | None = None
    cap: Decimal | None = None
    amount: Decimal | None = None
    seller: str | None = None
    minimum_amount: Decimal | None = None
    minimum_base: Literal["eligible_items", "whole_order"] | None = None
    eligible_product_ids: frozenset[str] | None = None
    eligibility_known: bool = True
    stackable: bool | None = None
    multi_use: bool = False
    expires_on: date | None = None
    cashback_provider: str | None = None
