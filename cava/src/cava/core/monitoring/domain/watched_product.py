from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class WatchedProduct:
    """A product whose prices Cava keeps following."""

    product_id: UUID
    watched_since: datetime

    def __post_init__(self) -> None:
        if self.watched_since.tzinfo is None or self.watched_since.utcoffset() is None:
            raise ValueError(
                f"product {self.product_id} is watched since a naive datetime {self.watched_since.isoformat()}"
            )
