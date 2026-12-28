from collections.abc import Iterable, Mapping
from datetime import datetime

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.cashback import CashbackRule
from cava.core.planning.domain.coupon import Coupon, CouponPriceBaseRule
from cava.core.planning.domain.offer import Offer, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import ShoppingList, ShoppingListId
from cava.core.planning.domain.source_shipping import QuotedShipping, apply_quotes
from cava.core.planning.domain.values import OrderGroup, ProductId


class InMemoryOfferCatalog:
    """Offers held in memory, for the JSON fixture and for tests; `CollectedOfferCatalog` reads collected data."""

    def __init__(
        self,
        offers: Iterable[Offer],
        shipping_rules: Iterable[ShippingRule],
        pix_rules: Iterable[PixDiscountRule] = (),
        failing_sources: Iterable[str] = (),
        listings_awaiting_review: int = 0,
    ) -> None:
        self._offers = tuple(offers)
        self._shipping_rules = tuple(shipping_rules)
        self._pix_rules = tuple(pix_rules)
        self._failing_sources = frozenset(failing_sources)
        self._listings_awaiting_review = listings_awaiting_review

    def offers_for(
        self, product_ids: frozenset[ProductId], quotes: Mapping[OrderGroup, QuotedShipping] | None = None
    ) -> tuple[Offer, ...]:
        """The arrival dates are the offers' own: the fixture has no estimate for a quote's days to replace."""
        return tuple(offer for offer in self._offers if offer.product_id in product_ids)

    def shipping_rules_for(
        self, order_groups: frozenset[OrderGroup], quotes: Mapping[OrderGroup, QuotedShipping] | None = None
    ) -> tuple[ShippingRule, ...]:
        ordered = sorted(order_groups, key=lambda group: group.sort_key)
        return apply_quotes(self._shipping_rules, ordered, quotes or {})

    def pix_rules_for(self, sources: frozenset[str]) -> tuple[PixDiscountRule, ...]:
        return tuple(rule for rule in self._pix_rules if rule.source in sources)

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        return self._failing_sources & sources

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        """The number it was given, whatever the products."""
        return self._listings_awaiting_review


class InMemoryCouponCatalog:
    """Coupons held in memory: the JSON fixture's catalog; it ignores the planning instant."""

    def __init__(
        self,
        coupons: Iterable[Coupon] = (),
        coupon_price_bases: Iterable[CouponPriceBaseRule] = (),
    ) -> None:
        self._coupons = tuple(coupons)
        self._coupon_price_bases = tuple(coupon_price_bases)

    def coupons_for(self, order_groups: frozenset[OrderGroup], at: datetime) -> tuple[Coupon, ...]:
        return tuple(coupon for coupon in self._coupons if coupon.order_group in order_groups)

    def coupon_price_bases_for(self, sources: frozenset[str]) -> tuple[CouponPriceBaseRule, ...]:
        return tuple(rule for rule in self._coupon_price_bases if rule.source in sources)


class InMemoryCashbackCatalog:
    """Cashback rules held in memory, for the JSON fixture and tests; `DiscountsCashbackCatalog` reads stored ones."""

    def __init__(self, rules: Iterable[CashbackRule] = ()) -> None:
        self._rules = tuple(rules)

    def cashback_rules_for(self, sources: frozenset[str]) -> tuple[CashbackRule, ...]:
        return tuple(rule for rule in self._rules if rule.source in sources)


class InMemoryShoppingListRepository:
    def __init__(self) -> None:
        self._shopping_lists: dict[ShoppingListId, ShoppingList] = {}

    def add(self, shopping_list: ShoppingList) -> None:
        self._shopping_lists[shopping_list.shopping_list_id] = shopping_list

    def get(self, shopping_list_id: ShoppingListId) -> ShoppingList | None:
        return self._shopping_lists.get(shopping_list_id)

    def list_all(self) -> tuple[ShoppingList, ...]:
        """Newest first: created_at descending, then id descending (the ShoppingListRepository contract)."""
        return tuple(
            sorted(
                self._shopping_lists.values(),
                key=lambda shopping_list: (shopping_list.created_at, shopping_list.shopping_list_id.value),
                reverse=True,
            )
        )


class InMemoryBuyPlanRepository:
    def __init__(self) -> None:
        self._buy_plans: dict[BuyPlanId, BuyPlan] = {}

    def add(self, buy_plan: BuyPlan) -> None:
        self._buy_plans[buy_plan.buy_plan_id] = buy_plan

    def get(self, buy_plan_id: BuyPlanId) -> BuyPlan | None:
        return self._buy_plans.get(buy_plan_id)

    def list_all(self) -> tuple[BuyPlan, ...]:
        """Newest first: created_at descending, then id descending (the BuyPlanRepository contract)."""
        return tuple(
            sorted(
                self._buy_plans.values(),
                key=lambda buy_plan: (buy_plan.created_at, buy_plan.buy_plan_id.value),
                reverse=True,
            )
        )

    def list_for(self, shopping_list_id: ShoppingListId) -> tuple[BuyPlan, ...]:
        """Oldest first: created_at ascending, then id ascending (the BuyPlanRepository contract)."""
        return tuple(
            sorted(
                (buy_plan for buy_plan in self._buy_plans.values() if buy_plan.shopping_list_id == shopping_list_id),
                key=lambda buy_plan: (buy_plan.created_at, buy_plan.buy_plan_id.value),
            )
        )
