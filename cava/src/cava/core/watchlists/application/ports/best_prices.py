from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class BestPrice:
    price: Money
    source: str
    seen_at: datetime


class BestPrices(Protocol):
    def best_for(self, product_ids: frozenset[UUID], at: datetime) -> Mapping[UUID, BestPrice]:
        """Per product its cheapest fresh new offer; a product without one is absent."""
        ...
