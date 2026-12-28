from dataclasses import dataclass
from datetime import datetime

from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class PricePoint:
    """One trusted price a product was seen at: the lower of a snapshot's card and PIX prices."""

    product_id: str
    source_id: SourceId
    seen_at: datetime
    price: Money
