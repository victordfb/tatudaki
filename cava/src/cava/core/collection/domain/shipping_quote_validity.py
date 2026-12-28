import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money

QUOTE_VALIDITY = timedelta(hours=24)  # the same boundary as the staleness of offers (Q30 D4)

type BasketLine = tuple[str, str, int]  # seller external id, listing external id, quantity


@dataclass(frozen=True, slots=True)
class BasketKey:
    """Which basket a quote is for: the sorted lines, so the same items in another order are the same basket.
    Prices and addresses are not part of it (Q48 D2)."""

    lines: tuple[BasketLine, ...]

    def __post_init__(self) -> None:
        if not self.lines:
            raise ValueError("a basket needs at least one line")
        if list(self.lines) != sorted(self.lines) or len({line[:2] for line in self.lines}) != len(self.lines):
            raise ValueError("the lines of a basket key are sorted and have one line per listing")

    @classmethod
    def of(cls, items: Iterable[BasketItem]) -> BasketKey:
        quantities: Counter[tuple[str, str]] = Counter()
        for item in items:
            quantities[item.listing_key.seller_external_id, item.listing_key.external_id] += item.quantity
        lines = sorted((seller, external_id, quantity) for (seller, external_id), quantity in quantities.items())
        return cls(tuple(lines))

    @classmethod
    def from_text(cls, text: str) -> BasketKey:
        return cls(
            tuple((str(seller), str(external_id), int(quantity)) for seller, external_id, quantity in json.loads(text))
        )

    @property
    def text(self) -> str:
        return json.dumps(self.lines, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class StoredShippingQuote:
    """A quote as read from a source, for one CEP and one basket (BR-COL-15)."""

    source_id: SourceId
    cep: Cep
    basket: BasketKey
    fee: Money
    delivery_business_days: int | None
    quoted_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "quoted_at", in_business_time_zone(self.quoted_at))
        ShippingQuote(self.fee, self.delivery_business_days)  # refuses a negative fee or estimate now

    @property
    def quote(self) -> ShippingQuote:
        return ShippingQuote(self.fee, self.delivery_business_days)

    def is_valid_at(self, now: datetime) -> bool:
        """Exactly 24 h old is still valid, and so is a time in the future, as for stale offers."""
        return now - self.quoted_at <= QUOTE_VALIDITY
