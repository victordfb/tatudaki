from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money


def is_valid_target(target_price: Money | None) -> bool:
    return target_price is None or target_price.is_positive()


@dataclass(frozen=True, slots=True)
class WatchlistItem:
    """A product a person wants to be told about, with the price they would like to pay for it."""

    product_id: UUID
    target_price: Money | None
    added_at: datetime

    def __post_init__(self) -> None:
        if not is_valid_target(self.target_price):
            raise ValueError(f"the target price of {self.product_id} must be positive, got {self.target_price}")
        object.__setattr__(self, "added_at", in_business_time_zone(self.added_at))

    def with_target(self, target_price: Money | None) -> WatchlistItem:
        return WatchlistItem(self.product_id, target_price, self.added_at)
