from dataclasses import dataclass
from datetime import datetime
from typing import Never

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives, Money and datetimes only.


@dataclass(frozen=True, slots=True)
class BestOfferView:
    product_id: str
    price: Money  # the lower of the card and PIX unit prices; shipping and coupons are not in it
    payment_method: str  # "pix" | "card"
    source: str
    seller: str | None
    seen_at: datetime  # aware, America/Sao_Paulo


@dataclass(frozen=True, slots=True)
class ListBestOffers(Query[tuple[BestOfferView, ...], Never]):
    """Per product, the cheapest new offer that is fresh at `at`: open, in stock, seen within 24 hours and sold by
    a source that is not failing. A product without such an offer is absent; the answer is ordered by product id."""

    product_ids: frozenset[str]
    at: datetime
