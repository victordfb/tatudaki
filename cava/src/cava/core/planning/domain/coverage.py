from collections.abc import Collection, Iterable, Sequence
from datetime import datetime

from cava.core.planning.domain.offer import STALE_AFTER, Offer
from cava.core.planning.domain.values import ProductId


def sources_with_fresh_offer(
    offers: Iterable[Offer],
    products: Collection[ProductId],
    used_allowed: bool,
    failing_sources: frozenset[str],
    now: datetime,
    registered_sources: Sequence[str],
) -> tuple[str, ...]:
    """The registered sources, in order, that have an offer of one of the products that a plan could buy now.

    The rule is the plans' own (`PlanProblem`): not older than 24 h and not from a failing source. Stock is ignored.
    """
    covering = {
        offer.order_group.source
        for offer in offers
        if offer.product_id in products
        and (used_allowed or not offer.condition.counts_as_used)
        and offer.order_group.source not in failing_sources
        and not offer.is_older_than(STALE_AFTER, now)
    }
    return tuple(source for source in registered_sources if source in covering)
