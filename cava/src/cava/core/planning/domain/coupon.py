from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from cava.core.planning.domain.values import OrderGroup, ProductId
from cava.core.shared_kernel.money import Money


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


@dataclass(frozen=True, slots=True)
class PercentOff:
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
class AmountOff:
    amount: Money

    def __post_init__(self) -> None:
        if not self.amount.is_positive():
            raise ValueError(f"a fixed coupon amount must be positive, got {self.amount}")


@dataclass(frozen=True, slots=True)
class FreeShipping:
    """Waives the shipping of the order it is used on (BR-BP-12); it never discounts items."""


type CouponDiscount = PercentOff | AmountOff | FreeShipping


class CouponVerification(StrEnum):
    """Whether a coupon worked recently (BR-DSC-5); how a coupon gets its state belongs to Discounts (#26, #33)."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"


class CouponMinimumBase(StrEnum):
    ELIGIBLE_ITEMS = "eligible_items"
    WHOLE_ORDER = "whole_order"


@dataclass(frozen=True, slots=True)
class CouponMinimum:
    """A minimum purchase, always on an explicit base; a coupon without a minimum has no CouponMinimum at all."""

    amount: Money
    base: CouponMinimumBase

    def __post_init__(self) -> None:
        if not self.amount.is_positive():
            raise ValueError(f"a coupon minimum must be positive, got {self.amount}")


class CouponPriceBase(StrEnum):
    """The prices a PIX-paid order's coupon is computed on; a card-paid order always uses card prices (BR-DSC-8)."""

    PIX_PRICE = "pix_price"
    CARD_PRICE = "card_price"


@dataclass(frozen=True, slots=True)
class CouponPriceBaseRule:
    """A source's "coupon on card price" setting; a source without a rule uses PIX_PRICE (BR-DSC-8)."""

    source: str
    base: CouponPriceBase

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("a coupon price base rule needs a source")


@dataclass(frozen=True, slots=True)
class Coupon:
    """Coupon terms as planning sees them; identified inside a problem by (order_group, code)."""

    code: CouponCode
    order_group: OrderGroup
    discount: CouponDiscount
    minimum: CouponMinimum | None = None  # None: no minimum
    eligible_products: frozenset[ProductId] | None = None  # None: every item of the order is eligible
    stackable: bool | None = None  # None: unknown, treated as non-stackable (BR-DSC-6)
    multi_use: bool = False  # False: the code is used at most once per plan (BR-DSC-9)
    expires_at: datetime | None = None  # None: no known expiry
    verification: CouponVerification = CouponVerification.UNVERIFIED  # unknown: never counted in the primary total
    eligibility_known: bool = True  # False: e.g. category-limited; eligible_products is then a best guess (BR-DSC-2)
    cashback_provider: str | None = None  # None: from a promo page, an aggregator or manual entry (BR-DSC-12)

    def __post_init__(self) -> None:
        if self.eligible_products is not None:
            if not self.eligible_products:
                raise ValueError(f"coupon {self.code.value} has an empty set of eligible products")
            object.__setattr__(self, "eligible_products", frozenset(self.eligible_products))
        if self.expires_at is not None and (self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None):
            raise ValueError(f"coupon {self.code.value} expires at a naive datetime {self.expires_at.isoformat()}")
        if self.cashback_provider is not None and not self.cashback_provider.strip():
            raise ValueError(f"coupon {self.code.value} has a blank cashback provider")

    @property
    def is_stackable(self) -> bool:
        """Unknown stacking: a discount coupon is non-stackable (BR-DSC-6); a free-shipping coupon combines with a
        discount coupon (BR-BP-12)."""
        if self.is_free_shipping:
            return self.stackable is not False
        return self.stackable is True

    @property
    def is_free_shipping(self) -> bool:
        return isinstance(self.discount, FreeShipping)

    @property
    def is_failed(self) -> bool:
        return self.verification is CouponVerification.FAILED

    @property
    def is_verified(self) -> bool:
        """Counts in the primary total: verified, with known eligibility (BR-DSC-2, BR-DSC-5)."""
        return self.verification is CouponVerification.VERIFIED and self.eligibility_known

    @property
    def usage_key(self) -> tuple[str, CouponCode]:
        """The scope of single use (BR-DSC-9): one code of one source, across every order group of that source."""
        return (self.order_group.source, self.code)

    @property
    def max_discount(self) -> Money | None:
        match self.discount:
            case PercentOff(cap=cap):
                return cap
            case AmountOff(amount=amount):
                return amount
            case FreeShipping():
                return Money.zero()

    def is_expired_at(self, instant: datetime) -> bool:
        """Expiry is inclusive: a coupon expiring at 23:59 is still valid at 23:59."""
        return self.expires_at is not None and instant > self.expires_at

    def covers(self, product_id: ProductId) -> bool:
        return self.eligible_products is None or product_id in self.eligible_products

    def minimum_met_by(self, eligible_subtotal: Money, order_subtotal: Money) -> bool:
        """Both subtotals are at the coupon base price (BR-DSC-8)."""
        if self.minimum is None:
            return True
        match self.minimum.base:
            case CouponMinimumBase.ELIGIBLE_ITEMS:
                return eligible_subtotal >= self.minimum.amount
            case CouponMinimumBase.WHOLE_ORDER:
                return order_subtotal >= self.minimum.amount

    def waives_shipping_for(self, eligible_subtotal: Money, order_subtotal: Money) -> bool:
        """A free-shipping coupon waives shipping when the order holds an eligible item and meets its minimum, both
        subtotals at the coupon base price before discounts (BR-BP-12, BR-DSC-8)."""
        return (
            self.is_free_shipping
            and eligible_subtotal.is_positive()
            and self.minimum_met_by(eligible_subtotal, order_subtotal)
        )

    def discount_on(self, eligible_subtotal: Money) -> Money:
        """The discount on an eligible subtotal, half-up to the centavo, ignoring the minimum (BR-BP-10, BR-DSC-15)."""
        match self.discount:
            case PercentOff(percent, cap):
                discount = Money.rounded_half_up(eligible_subtotal.scaled_by(percent) / Decimal(100))
                return discount if cap is None else min(discount, cap)
            case AmountOff(amount):
                return min(amount, eligible_subtotal)
            case FreeShipping():
                return Money.zero()
