from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.queries.list_coupons import CouponView
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.desktop.formatting import (
    INVALID_DATE,
    format_date,
    format_money,
    format_rate,
    parse_amount,
    parse_deadline,
    parse_optional_amount,
    parse_percent,
)
from cava.desktop.messages import (
    CAP_TEXT,
    COUPON_FIELD_BASE_MISSING,
    COUPON_FIELD_CODE_MISSING,
    COUPON_FIELD_SOURCE_MISSING,
    COUPON_FIELD_VALUE_MISSING,
    FREE_SHIPPING,
    NO_EXPIRY,
    ORIGIN_ACCOUNT,
    ORIGIN_MANUAL,
    ORIGIN_SCRAPED,
    OWN_SELLER,
    VERIFICATION_EXPIRED,
    VERIFICATION_FAILED,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
)


@dataclass(frozen=True, slots=True)
class CouponRowModel:
    coupon_id: UUID
    source: str
    seller: str
    code: str
    discount: str
    expiry: str
    verification: str
    origin: str
    is_expired: bool
    is_failed: bool


def build_coupon_rows(views: tuple[CouponView, ...]) -> tuple[CouponRowModel, ...]:
    return tuple(_row(view) for view in views)


def _row(view: CouponView) -> CouponRowModel:
    return CouponRowModel(
        coupon_id=view.coupon_id,
        source=view.source,
        seller=view.seller or OWN_SELLER,
        code=view.code,
        discount=_discount(view),
        expiry=NO_EXPIRY if view.expires_at is None else format_date(view.expires_at.date()),
        verification=_verification(view),
        origin=_origin(view),
        is_expired=view.is_expired,
        is_failed=view.verification == "failed",
    )


def _discount(view: CouponView) -> str:
    match view.discount_kind:
        case "percent":
            rate = format_rate(view.percent or Decimal(0))
            if view.cap is None:
                return rate
            return f"{rate} ({CAP_TEXT.format(cap=format_money(Money.of(view.cap)))})"
        case "amount":
            return format_money(Money.of(view.amount or Decimal(0)))
        case "free_shipping":
            return FREE_SHIPPING


def _verification(view: CouponView) -> str:
    if view.is_expired:
        return VERIFICATION_EXPIRED
    match view.verification:
        case "verified":
            until = view.verified_until
            return VERIFICATION_VERIFIED.format(day="" if until is None else format_date(until.date())).strip()
        case "failed":
            return VERIFICATION_FAILED
        case "unverified":
            return VERIFICATION_UNVERIFIED


def _origin(view: CouponView) -> str:
    match view.provenance:
        case "manual":
            return ORIGIN_MANUAL
        case "scraped":
            return ORIGIN_SCRAPED if view.origin is None else f"{ORIGIN_SCRAPED} ({view.origin})"
        case "account":
            return ORIGIN_ACCOUNT


@dataclass(slots=True)
class CouponForm:
    """What the person typed, as text; `to_command` is the only place that reads it."""

    source: str = ""
    seller: str = ""
    code: str = ""
    discount_kind: Literal["percent", "amount", "free_shipping"] = "percent"
    value: str = ""
    cap: str = ""
    minimum: str = ""
    minimum_base: Literal["", "eligible_items", "whole_order"] = ""
    stackable: Literal["unknown", "yes", "no"] = "unknown"
    multi_use: bool = False
    expires_on: str = ""
    cashback_provider: str = ""

    def to_command(self, operator: str) -> Result[AddCoupon, str]:
        source = self.source.strip()
        code = self.code.strip()
        if not source:
            return Err(COUPON_FIELD_SOURCE_MISSING)
        if not code:
            return Err(COUPON_FIELD_CODE_MISSING)
        percent: Decimal | None = None
        amount: Decimal | None = None
        cap: Decimal | None = None
        match self.discount_kind:
            case "percent":
                if not self.value.strip():
                    return Err(COUPON_FIELD_VALUE_MISSING)
                match parse_percent(self.value):
                    case Err(message):
                        return Err(message)
                    case Ok(parsed_percent):
                        percent = parsed_percent
                match parse_optional_amount(self.cap):
                    case Err(message):
                        return Err(message)
                    case Ok(parsed_cap):
                        cap = None if parsed_cap is None else parsed_cap.amount
            case "amount":
                if not self.value.strip():
                    return Err(COUPON_FIELD_VALUE_MISSING)
                match parse_amount(self.value):
                    case Err(message):
                        return Err(message)
                    case Ok(parsed_amount):
                        amount = parsed_amount.amount
            case "free_shipping":
                pass
        minimum: Decimal | None = None
        match parse_optional_amount(self.minimum):
            case Err(message):
                return Err(message)
            case Ok(parsed_minimum):
                minimum = None if parsed_minimum is None else parsed_minimum.amount
        if minimum is not None and not self.minimum_base:
            return Err(COUPON_FIELD_BASE_MISSING)
        match parse_deadline(self.expires_on):
            case Err():
                return Err(INVALID_DATE)
            case Ok(expires_on):
                pass
        return Ok(
            AddCoupon(
                source=source,
                code=code,
                recorded_by=operator,
                discount_kind=self.discount_kind,
                percent=percent,
                cap=cap,
                amount=amount,
                seller=self.seller.strip() or None,
                minimum_amount=minimum,
                minimum_base=self.minimum_base or None if minimum is not None else None,
                eligibility_known=True,
                stackable={"unknown": None, "yes": True, "no": False}[self.stackable],
                multi_use=self.multi_use,
                expires_on=expires_on,
                cashback_provider=self.cashback_provider.strip() or None,
            )
        )
