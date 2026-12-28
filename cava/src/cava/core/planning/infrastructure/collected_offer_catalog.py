from collections import Counter
from collections.abc import Iterable, Mapping
from uuid import UUID

from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.identification.application.ports.review_item_repository import ReviewItemRepository
from cava.core.identification.domain.product import ProductId as IdentifiedProductId
from cava.core.planning.application.ports.shipping_estimate_adjuster import ShippingEstimateAdjuster
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.source_shipping import (
    QuotedShipping,
    SourceShippingEstimate,
    SourceShippingRate,
    expected_arrival_of,
    shipping_rule_of,
)
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.money import Money

type SellerKey = tuple[SourceId, str]


class CollectedOfferCatalog:
    """Offers from what Cava collected and identified; the only planning module that knows both contexts.

    It gives old offers and those of failing sources too: `PlanProblem` decides whether they are used.
    """

    def __init__(
        self,
        listings: ListingRepository,
        source_health: SourceHealthRepository,
        review_items: ReviewItemRepository,
        sources: Iterable[Source],
        shipping_rates: Iterable[SourceShippingRate],
        shipping_estimates: Iterable[SourceShippingEstimate] = (),
        calendar: BusinessCalendar | None = None,
        estimate_adjuster: ShippingEstimateAdjuster | None = None,
    ) -> None:
        self._listings = listings
        self._source_health = source_health
        self._review_items = review_items
        self._source_names = {source.source_id: source.name for source in sources}
        known_sources = frozenset(self._source_names.values())
        self._rates = _rates_by_source(shipping_rates, known_sources)
        self._estimates = _estimates_by_source(shipping_estimates, known_sources)
        self._calendar = BusinessCalendar() if calendar is None else calendar
        self._estimate_adjuster = estimate_adjuster

    def _current_estimates(self) -> Mapping[str, SourceShippingEstimate]:
        """The file's estimates stay the base; recorded purchases correct them on every call, never the file."""
        if self._estimate_adjuster is None:
            return self._estimates
        return self._estimate_adjuster.adjusted(self._estimates)

    def offers_for(
        self, product_ids: frozenset[ProductId], quotes: Mapping[OrderGroup, QuotedShipping] | None = None
    ) -> tuple[Offer, ...]:
        known_quotes = quotes or {}
        estimates = self._current_estimates()
        listings = [
            listing
            for listing in self._listings.open_listings_linked_to({product_id.value for product_id in product_ids})
            if listing.source_id in self._source_names
        ]
        snapshots = self._listings.newest_trusted_snapshots_of({listing.listing_id for listing in listings})
        priced = [
            (listing, snapshot, unit_prices)
            for listing in listings
            if (snapshot := snapshots.get(listing.listing_id)) is not None
            and (unit_prices := _unit_prices_of(snapshot))
        ]
        order_groups = self._order_groups_of([listing for listing, _, _ in priced])
        offers = []
        for listing, snapshot, unit_prices in priced:
            order_group = order_groups[_seller_key_of(listing)]
            arrival = expected_arrival_of(
                snapshot.seen_at,
                known_quotes.get(order_group),
                estimates.get(order_group.source),
                self._calendar,
            )
            offers.append(
                Offer(
                    offer_id=OfferId(str(listing.listing_id.value)),
                    product_id=ProductId(str(listing.product_id)),
                    order_group=order_group,
                    condition=Condition(listing.condition.value),
                    unit_prices=unit_prices,
                    stock=snapshot.stock,
                    per_customer_limit=listing.per_customer_limit,
                    seen_at=snapshot.seen_at,
                    expected_arrival=None if arrival is None else arrival.day,
                    arrival_is_estimated=False if arrival is None else arrival.is_estimated,
                )
            )
        return tuple(offers)

    def shipping_rules_for(
        self, order_groups: frozenset[OrderGroup], quotes: Mapping[OrderGroup, QuotedShipping] | None = None
    ) -> tuple[ShippingRule, ...]:
        """Omit a source without quote, rule or estimate: a fee is never assumed (BR-COL-14)."""
        known_quotes = quotes or {}
        estimates = self._current_estimates()
        rules = []
        for group in sorted(order_groups, key=lambda group: group.sort_key):
            rule = shipping_rule_of(
                group,
                known_quotes.get(group),
                self._rates.get(group.source),
                estimates.get(group.source),
            )
            if rule is not None:
                rules.append(rule)
        return tuple(rules)

    def pix_rules_for(self, sources: frozenset[str]) -> tuple[PixDiscountRule, ...]:
        """None: the connectors store the PIX price that the page shows."""
        return ()

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        failing = {health.source_id for health in self._source_health.list_all() if health.offers_are_stale}
        return sources & {name for source_id, name in self._source_names.items() if source_id in failing}

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        """Those with an open review item that has one of the products among its candidates."""
        awaiting = self._review_items.listings_awaiting_review_over(_identified_products(product_ids))
        listings = [self._listings.get(ListingId(listing_id)) for listing_id in awaiting]
        return sum(listing is not None and listing.is_open and listing.product_id is None for listing in listings)

    def _order_groups_of(self, listings: Iterable[Listing]) -> dict[SellerKey, OrderGroup]:
        """One per seller: sellers of one source with the same public name are told apart by their ids."""
        sellers = {_seller_key_of(listing): listing.seller for listing in listings}
        same_name = Counter((source_id, seller.public_name) for (source_id, _), seller in sellers.items())
        order_groups: dict[SellerKey, OrderGroup] = {}
        for key, seller in sellers.items():
            source_id, seller_id = key
            name: str | None = seller.public_name
            if seller_id == source_id.value:
                name = None
            elif same_name[source_id, seller.public_name] > 1:
                name = f"{seller.public_name} ({seller_id})"
            order_groups[key] = OrderGroup(self._source_names[source_id], name)
        return order_groups


def _rates_by_source(
    shipping_rates: Iterable[SourceShippingRate], known_sources: frozenset[str]
) -> dict[str, SourceShippingRate]:
    rates: dict[str, SourceShippingRate] = {}
    for rate in shipping_rates:
        if rate.source not in known_sources:
            raise ValueError(f"a shipping rate for the unknown source {rate.source}")
        if rate.source in rates:
            raise ValueError(f"two shipping rates for {rate.source}")
        rates[rate.source] = rate
    return rates


def _estimates_by_source(
    shipping_estimates: Iterable[SourceShippingEstimate], known_sources: frozenset[str]
) -> dict[str, SourceShippingEstimate]:
    estimates: dict[str, SourceShippingEstimate] = {}
    for estimate in shipping_estimates:
        if estimate.source not in known_sources:
            raise ValueError(f"a shipping estimate for the unknown source {estimate.source}")
        if estimate.source in estimates:
            raise ValueError(f"two shipping estimates for {estimate.source}")
        estimates[estimate.source] = estimate
    return estimates


def _seller_key_of(listing: Listing) -> SellerKey:
    return (listing.source_id, listing.seller.external_id)


def _unit_prices_of(snapshot: PriceSnapshot) -> frozendict[PaymentMethod, Money]:
    shown = {PaymentMethod.CARD: snapshot.card_price, PaymentMethod.PIX: snapshot.pix_price}
    return frozendict({method: price for method, price in shown.items() if price is not None})


def _identified_products(product_ids: Iterable[ProductId]) -> frozenset[IdentifiedProductId]:
    """Leaves out ids that no identified product can have, such as the names used in hand-made fixtures."""
    identified: set[IdentifiedProductId] = set()
    for product_id in product_ids:
        try:
            value = UUID(product_id.value)
        except ValueError:
            continue
        if str(value) == product_id.value:  # another spelling matches no listing's product either
            identified.add(IdentifiedProductId(value))
    return frozenset(identified)
