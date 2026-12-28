from dataclasses import dataclass
from datetime import datetime
from typing import Never

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives, Money and datetimes only.


@dataclass(frozen=True, slots=True)
class PricePointView:
    product_id: str
    source: str
    seen_at: datetime  # aware, America/Sao_Paulo
    price: Money


@dataclass(frozen=True, slots=True)
class ListPriceHistory(Query[tuple[PricePointView, ...], Never]):
    """The prices the products were seen at from `since` (included) until `before` (excluded), oldest first.

    Only trusted snapshots with a price count: not suspect, not out of stock, of new listings linked to the
    product, open or closed, of any source; the price is the lower of the card and PIX ones.
    """

    product_ids: frozenset[str]
    since: datetime
    before: datetime
