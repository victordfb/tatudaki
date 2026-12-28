from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from cava.core.planning.application.queries.list_best_offers import ListBestOffers
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.best_prices import BestPrice


class PlanningBestPrices:
    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def best_for(self, product_ids: frozenset[UUID], at: datetime) -> Mapping[UUID, BestPrice]:
        match self._mediator.send(ListBestOffers(frozenset(str(product_id) for product_id in product_ids), at)):
            case Ok(offers):
                return {UUID(offer.product_id): BestPrice(offer.price, offer.source, offer.seen_at) for offer in offers}
            case Err(error):
                raise RuntimeError(f"cannot read the best offers: {error.message}")
