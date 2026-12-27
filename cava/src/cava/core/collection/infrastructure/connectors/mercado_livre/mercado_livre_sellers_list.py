import dataclasses
from dataclasses import dataclass
from datetime import datetime

from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import ItemId
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import Offer
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_page import (
    ListedOffer,
    SellersPage,
)
from cava.core.shared_kernel.result import Err, Ok


@dataclass(frozen=True, slots=True)
class SellersList:
    """The offers of one catalog product, gathered from the pages of its sellers list."""

    listed: tuple[ListedOffer, ...] = ()
    total: int = 0

    def with_page(self, page: SellersPage) -> SellersList:
        """Adds what the page has that is new: the first sight of an item wins."""
        known_items = {listed.item_id for listed in self.listed}
        added: list[ListedOffer] = []
        for listed in page.offers:
            if listed.item_id is None or listed.item_id not in known_items:
                known_items.add(listed.item_id)
                added.append(listed)
        return dataclasses.replace(self, listed=(*self.listed, *added), total=max(self.total, page.total))

    @property
    def is_complete(self) -> bool:
        return len(self.listed) >= self.total

    @property
    def is_empty(self) -> bool:
        """The product has no sellers now, as opposed to a list whose offers could not be read."""
        return self.total == 0

    @property
    def has_readable_offer(self) -> bool:
        return any(isinstance(listed.offer, Ok) for listed in self.listed)

    @property
    def problems(self) -> tuple[str, ...]:
        """Why each unreadable offer could not be read."""
        return tuple(listed.offer.error for listed in self.listed if isinstance(listed.offer, Err))

    @property
    def item_count(self) -> int:
        return sum(listed.item_id is not None for listed in self.listed)

    def find(self, item_id: ItemId) -> ListedOffer | None:
        return next((listed for listed in self.listed if listed.item_id == item_id), None)

    def open_offers(self) -> tuple[tuple[Offer, datetime], ...]:
        """Every readable offer that is not closed, with when it was seen, in page order."""
        return tuple(
            (listed.offer.value, listed.seen_at)
            for listed in self.listed
            if isinstance(listed.offer, Ok) and isinstance(listed.offer.value, Offer)
        )
