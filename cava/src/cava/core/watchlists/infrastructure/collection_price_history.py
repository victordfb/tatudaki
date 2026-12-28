from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from cava.core.collection.application.queries.list_price_history import ListPriceHistory
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.domain.price_rules import HistoryPoint


class CollectionPriceHistory:
    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def points(
        self, product_ids: frozenset[UUID], since: datetime, before: datetime
    ) -> Mapping[UUID, tuple[HistoryPoint, ...]]:
        request = ListPriceHistory(frozenset(str(product_id) for product_id in product_ids), since, before)
        match self._mediator.send(request):
            case Ok(points):
                grouped: dict[UUID, list[HistoryPoint]] = defaultdict(list)
                for point in points:
                    grouped[UUID(point.product_id)].append(HistoryPoint(point.seen_at, point.price))
                return {product_id: tuple(values) for product_id, values in grouped.items()}
            case Err(error):
                raise RuntimeError(f"cannot read the price history: {error.message}")
