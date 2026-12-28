from dataclasses import dataclass
from typing import Protocol

from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class RecordedShipping:
    """What a recorded purchase really paid for shipping and waited; each is None when the person did not say."""

    shipping_paid: Money | None
    arrival_business_days: int | None


class ShippingActuals(Protocol):
    def recent(self, source: str, limit: int) -> tuple[RecordedShipping, ...]:
        """The newest recorded purchases of a source, newest placed first."""
        ...
