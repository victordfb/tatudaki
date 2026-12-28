from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from cava.core.collection.application.ports.listing_repository import ListingRepository
from cava.core.collection.application.ports.source_health_repository import SourceHealthRepository
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import Source, SourceId
from cava.core.identification.application.ports.match_decision_repository import MatchDecisionRepository
from cava.core.identification.domain.product import ProductId as IdentifiedProductId
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.money import Money

type SellerKey = tuple[SourceId, str]


@dataclass(frozen=True, slots=True)
class SourceShippingRate:
    """What each order group of a source pays for shipping, until real quotes replace it (#24, #25)."""

    source: str  # the display name
    fee: Money
    free_shipping_threshold: Money | None = None  # None: never free by subtotal

    def __post_init__(self) -> None:
        self.rule_for(OrderGroup(self.source))  # refuses a wrong rate now, not when a plan is made

    def rule_for(self, order_group: OrderGroup) -> ShippingRule:
        return ShippingRule(order_group, self.fee, self.free_shipping_threshold)


class CollectedOfferCatalog:
    """Offers from what Cava collected and identified; the only planning module that knows those contexts.

    It gives old offers and those of failing sources too: `PlanProblem` decides whether they are used.
    """

    def __init__(
        self,
        listings: ListingRepository,
        source_health: SourceHealthRepository,
        match_decisions: MatchDecisionRepository,
        sources: Iterable[Source],
        shipping_rates: Iterable[SourceShippingRate],
    ) -> None:
        self._listings = listings
        self._source_health = source_health
        self._match_decisions = match_decisions
        self._source_names = {source.source_id: source.name for source in sources}
        self._rates = _rates_by_source(shipping_rates, frozenset(self._source_names.values()))

    def offers_for(self, product_ids: frozenset[ProductId]) -> tuple[Offer, ...]:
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
        return tuple(
            Offer(
                offer_id=OfferId(str(listing.listing_id.value)),
                product_id=ProductId(str(listing.product_id)),
                order_group=order_groups[_seller_key_of(listing)],
                condition=Condition(listing.condition.value),
                unit_prices=unit_prices,
                stock=snapshot.stock,
                per_customer_limit=listing.per_customer_limit,
                seen_at=snapshot.seen_at,
                expected_arrival=None,  # unknown until delivery times are collected (#25)
            )
            for listing, snapshot, unit_prices in priced
        )

    def shipping_rules_for(self, order_groups: frozenset[OrderGroup]) -> tuple[ShippingRule, ...]:
        """None for a source without a rate: a fee is never assumed."""
        return tuple(
            self._rates[group.source].rule_for(group)
            for group in sorted(order_groups, key=lambda group: group.sort_key)
            if group.source in self._rates
        )

    def pix_rules_for(self, sources: frozenset[str]) -> tuple[PixDiscountRule, ...]:
        """None: the connectors store the PIX price that the page shows."""
        return ()

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        failing = {health.source_id for health in self._source_health.list_all() if health.offers_are_stale}
        return sources & {name for source_id, name in self._source_names.items() if source_id in failing}

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        """Those whose codes point to two products, one of them given; #22 adds the text candidates."""
        in_conflict = self._match_decisions.listings_in_conflict_over(_identified_products(product_ids))
        listings = [self._listings.get(ListingId(listing_id)) for listing_id in in_conflict]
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
