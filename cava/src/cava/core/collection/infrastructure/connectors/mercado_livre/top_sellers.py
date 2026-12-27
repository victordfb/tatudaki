"""Which sellers of one product a search collects."""

from cava.core.collection.domain.listing_details import Condition
from cava.core.collection.domain.observation import ObservedListing
from cava.core.shared_kernel.money import Money

MAX_SELLERS_PER_PRODUCT = 5


def top_sellers(offers: tuple[ObservedListing, ...]) -> tuple[ObservedListing, ...]:
    """The best available offer of each of the first sellers: new ones first, then by the lowest price shown."""
    priced = [(offer, price) for offer in offers if (price := _lowest_price(offer)) is not None and offer.stock != 0]
    # The sort is stable, so equal prices keep page order.
    ranked = sorted(priced, key=lambda candidate: (candidate[0].condition is not Condition.NEW, candidate[1]))
    best_by_seller: dict[str, ObservedListing] = {}
    for offer, _ in ranked:
        best_by_seller.setdefault(offer.seller.external_id, offer)
    return tuple(best_by_seller.values())[:MAX_SELLERS_PER_PRODUCT]


def _lowest_price(offer: ObservedListing) -> Money | None:
    return min((price for price in (offer.card_price, offer.pix_price) if price is not None), default=None)
