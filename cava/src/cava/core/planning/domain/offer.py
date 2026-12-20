from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True, order=True)
class OfferId:
    value: str

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("an offer id cannot be blank")


@dataclass(frozen=True, slots=True)
class Offer:
    offer_id: OfferId
    product_id: ProductId
    order_group: OrderGroup
    condition: Condition
    unit_prices: frozendict[PaymentMethod, Money]
    stock: int | None  # None: the source does not show its stock
    per_customer_limit: int | None  # None: no per-customer limit
    seen_at: datetime
    expected_arrival: date | None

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

    @property
    def available_units(self) -> int | None:
        """Units one customer can buy: the smallest known bound, or None (unlimited) when neither is known."""
        known_bounds = [bound for bound in (self.stock, self.per_customer_limit) if bound is not None]
        return min(known_bounds) if known_bounds else None

    def unit_price_for(self, payment_method: PaymentMethod) -> Money | None:
        return self.unit_prices.get(payment_method)


@dataclass(frozen=True, slots=True)
class ShippingRule:
    """Fixed shipping fee charged once per placed order of the group (BR-BP-6, without threshold yet)."""

    order_group: OrderGroup
    fee: Money

    def __post_init__(self) -> None:
        if self.fee.is_negative():
            raise ValueError(f"the shipping fee of {self.order_group.display_name} cannot be negative, got {self.fee}")
