from typing import Never

from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.queries.list_best_offers import BestOfferView, ListBestOffers
from cava.core.planning.domain.offer import STALE_AFTER, Offer
from cava.core.planning.domain.values import Condition, PaymentMethod, ProductId
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok, Result


class ListBestOffersHandler:
    def __init__(self, offers: OfferCatalog) -> None:
        self._offers = offers

    def handle(self, request: ListBestOffers) -> Result[tuple[BestOfferView, ...], Never]:
        if not request.product_ids:
            return Ok(())
        candidates = [
            offer
            for offer in self._offers.offers_for(frozenset(ProductId(product_id) for product_id in request.product_ids))
            if offer.condition is Condition.NEW
            and offer.stock != 0
            and not offer.is_older_than(STALE_AFTER, request.at)
        ]
        failing = self._offers.failing_sources_for(frozenset(offer.order_group.source for offer in candidates))
        best: dict[str, tuple[Offer, PaymentMethod, Money]] = {}
        for offer in candidates:
            if offer.order_group.source in failing:
                continue
            method, price = _cheapest_price_of(offer)
            key = offer.product_id.value
            if key not in best or _rank(offer, price) < _rank(best[key][0], best[key][2]):
                best[key] = (offer, method, price)
        return Ok(tuple(_view_of(*best[key]) for key in sorted(best)))


def _cheapest_price_of(offer: Offer) -> tuple[PaymentMethod, Money]:
    # PIX wins a tie because it is the cheaper way to pay when the prices are equal.
    method, price = min(offer.unit_prices.items(), key=lambda entry: (entry[1], entry[0] is not PaymentMethod.PIX))
    return method, price


def _rank(offer: Offer, price: Money) -> tuple[Money, tuple[str, str], str]:
    return (price, offer.order_group.sort_key, offer.offer_id.value)


def _view_of(offer: Offer, method: PaymentMethod, price: Money) -> BestOfferView:
    return BestOfferView(
        product_id=offer.product_id.value,
        price=price,
        payment_method=method.value,
        source=offer.order_group.source,
        seller=offer.order_group.seller,
        seen_at=in_business_time_zone(offer.seen_at),
    )
