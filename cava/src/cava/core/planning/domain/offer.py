import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.money import Money

STALE_AFTER = timedelta(hours=24)


class ShippingBasis(StrEnum):
    """Where an order group's shipping terms came from, in order of preference (BR-COL-14)."""

    QUOTE = "quote"
    RULE = "rule"
    ESTIMATE = "estimate"


class FeeCharge(StrEnum):
    """Whether a shipping fee is charged once per order or for every unit of it."""

    PER_ORDER = "per_order"
    PER_ITEM = "per_item"


@dataclass(frozen=True, slots=True, order=True)
class OfferId:
    value: str

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("an offer id cannot be blank")


@dataclass(frozen=True, slots=True)
class Offer:
    """A listing as last seen; unit_prices[CARD] is the single-payment (1x) price, instalments are ignored (BR-BP-8)."""

    offer_id: OfferId
    product_id: ProductId
    order_group: OrderGroup
    condition: Condition
    unit_prices: frozendict[PaymentMethod, Money]
    stock: int | None  # None: the source does not show its stock
    per_customer_limit: int | None  # None: no per-customer limit
    seen_at: datetime
    expected_arrival: date | None
    arrival_is_estimated: bool = False

    def __post_init__(self) -> None:
        unit_prices: Mapping[PaymentMethod, Money] = self.unit_prices
        if not unit_prices:
            raise ValueError(f"offer {self.offer_id.value} has no price")
        for payment_method, unit_price in unit_prices.items():
            if not unit_price.is_positive():
                raise ValueError(f"offer {self.offer_id.value} has a non-positive {payment_method} price {unit_price}")
        object.__setattr__(self, "unit_prices", frozendict(unit_prices))
        if self.stock is not None and self.stock < 0:
            raise ValueError(f"offer {self.offer_id.value} has a negative stock {self.stock}")
        if self.per_customer_limit is not None and self.per_customer_limit < 0:
            raise ValueError(f"offer {self.offer_id.value} has a negative per-customer limit {self.per_customer_limit}")
        if self.seen_at.tzinfo is None or self.seen_at.utcoffset() is None:
            raise ValueError(f"offer {self.offer_id.value} was seen at a naive datetime {self.seen_at.isoformat()}")
        if self.arrival_is_estimated and self.expected_arrival is None:
            raise ValueError(f"offer {self.offer_id.value} cannot be marked as an estimated arrival without a date")

    @property
    def available_units(self) -> int | None:
        """Units one customer can buy: the smallest known bound, or None (unlimited) when neither is known."""
        known_bounds = [bound for bound in (self.stock, self.per_customer_limit) if bound is not None]
        return min(known_bounds) if known_bounds else None

    def is_older_than(self, age: timedelta, now: datetime) -> bool:
        # In UTC, because Python subtracts wall-clock times when both datetimes share one time zone object.
        return now.astimezone(UTC) - self.seen_at.astimezone(UTC) > age

    def days_late(self, deadline: date) -> int:
        """Calendar days between the deadline and the arrival, 0 when it arrives by the deadline day (BR-BP-22)."""
        if self.expected_arrival is None:
            raise ValueError(f"offer {self.offer_id.value} has no expected arrival to compare with a deadline")
        return max(0, (self.expected_arrival - deadline).days)

    def unit_price_for(self, payment_method: PaymentMethod) -> Money | None:
        return self.unit_prices.get(payment_method)

    def with_pix_rule(self, rule: PixDiscountRule) -> Offer:
        """Prices PIX from the source rule only when the listing shows no PIX price of its own (BR-DSC-10)."""
        if rule.source != self.order_group.source:
            raise ValueError(
                f"the PIX rule of {rule.source} cannot price offer {self.offer_id.value} at {self.order_group.source}"
            )
        card_price = self.unit_prices.get(PaymentMethod.CARD)
        if PaymentMethod.PIX in self.unit_prices or card_price is None:
            return self
        derived_pix_price = rule.pix_price_for(card_price)
        if derived_pix_price is None:
            return self
        return dataclasses.replace(
            self, unit_prices=frozendict({**self.unit_prices, PaymentMethod.PIX: derived_pix_price})
        )


@dataclass(frozen=True, slots=True)
class ShippingRule:
    """The shipping terms of one order group, whatever their basis: a fee charged once per placed order or per unit,
    waived when the order's items subtotal at the prices paid, before coupons, reaches the free-shipping threshold
    (BR-BP-6)."""

    order_group: OrderGroup
    fee: Money
    free_shipping_threshold: Money | None = None  # None: the group never ships free by subtotal
    charge: FeeCharge = FeeCharge.PER_ORDER
    basis: ShippingBasis = ShippingBasis.RULE

    def __post_init__(self) -> None:
        if self.fee.is_negative():
            raise ValueError(f"the shipping fee of {self.order_group.display_name} cannot be negative, got {self.fee}")
        if self.free_shipping_threshold is not None and not self.free_shipping_threshold.is_positive():
            raise ValueError(
                f"the free-shipping threshold of {self.order_group.display_name} must be positive, "
                f"got {self.free_shipping_threshold}"
            )

    def shipping_for(self, items_subtotal: Money, units: int) -> Money:
        if self.free_shipping_threshold is not None and items_subtotal >= self.free_shipping_threshold:
            return Money.zero()
        return self.fee * units if self.charge is FeeCharge.PER_ITEM else self.fee


@dataclass(frozen=True, slots=True)
class PixDiscountRule:
    """A source's advertised PIX discount over the card (1x) price; a listing's own PIX price wins (BR-DSC-10)."""

    source: str
    discount_percent: Decimal

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("a PIX rule needs a source")
        if type(self.discount_percent) is not Decimal:
            raise TypeError(
                f"the PIX discount of {self.source} needs a Decimal percent, got {type(self.discount_percent).__name__}"
            )
        if not Decimal(0) < self.discount_percent < Decimal(100):
            raise ValueError(
                f"the PIX discount of {self.source} must be between 0 and 100 percent, got {self.discount_percent}"
            )

    def pix_price_for(self, card_price: Money) -> Money | None:
        """Per unit, half-up to the centavo; None when nothing is left to pay (the offer stays card only)."""
        pix_price = Money.rounded_half_up(card_price.scaled_by(Decimal(100) - self.discount_percent) / Decimal(100))
        return pix_price if pix_price.is_positive() else None
