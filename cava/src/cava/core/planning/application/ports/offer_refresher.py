from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from cava.core.planning.domain.values import ProductId

REFRESH_AFTER = timedelta(hours=2)  # offers older than this are read again before a purchase plan (BR-BP-28)


@dataclass(frozen=True, slots=True)
class OfferRefresh:
    attempted: bool  # False: no listing was old enough, nothing was read
    failed_sources: tuple[str, ...] = ()  # source names whose listings could not be refreshed, sorted


class OfferRefresher(Protocol):
    def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
        """Reads again the open listings of the products whose newest trusted snapshot is older than `older_than`.

        It never raises: a failure is reported in the answer.
        """
        ...
