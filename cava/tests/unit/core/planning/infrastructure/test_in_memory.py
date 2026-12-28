import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, PlannedItem, SourceOrder
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponPriceBase, CouponPriceBaseRule
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
TERABYTE = OrderGroup("Terabyte")


def an_offer(offer_id: str, product: str, group: OrderGroup) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("100.00")}),
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )


def a_plan(created_at: datetime, buy_plan_id: BuyPlanId | None = None) -> BuyPlan:
    item = PlannedItem(
        1, "SSD", ProductId("ssd"), OfferId("kabum-ssd"), PaymentMethod.CARD, Quantity(1), Money.of("100.00"), ()
    )
    return BuyPlan(
        buy_plan_id=buy_plan_id or BuyPlanId.new(),
        shopping_list_id=ShoppingListId.new(),
        created_at=created_at,
        source_orders=(SourceOrder(KABUM, (item,), Money.zero()),),
    )


def test_offer_catalog_returns_offers_of_the_requested_products_in_insertion_order() -> None:
    pichau_ssd = an_offer("pichau-ssd", "ssd", PICHAU)
    kabum_cable = an_offer("kabum-cable", "cable", KABUM)
    kabum_ssd = an_offer("kabum-ssd", "ssd", KABUM)
    catalog = InMemoryOfferCatalog([pichau_ssd, kabum_cable, kabum_ssd], [])

    assert catalog.offers_for(frozenset({ProductId("ssd")})) == (pichau_ssd, kabum_ssd)
    assert catalog.offers_for(frozenset({ProductId("gpu")})) == ()


def test_offer_catalog_returns_the_shipping_rules_of_the_requested_groups() -> None:
    kabum_rule = ShippingRule(KABUM, Money.of("25.00"))
    pichau_rule = ShippingRule(PICHAU, Money.zero())
    catalog = InMemoryOfferCatalog([], [kabum_rule, pichau_rule])

    assert catalog.shipping_rules_for(frozenset({PICHAU, TERABYTE})) == (pichau_rule,)


def test_offer_catalog_returns_the_pix_rules_of_the_requested_sources_in_insertion_order() -> None:
    pichau_rule = PixDiscountRule("Pichau", Decimal("12"))
    terabyte_rule = PixDiscountRule("Terabyte", Decimal("5"))
    kabum_rule = PixDiscountRule("Kabum", Decimal("10"))
    catalog = InMemoryOfferCatalog([], [], [pichau_rule, terabyte_rule, kabum_rule])

    assert catalog.pix_rules_for(frozenset({"Kabum", "Pichau", "Mercado Livre"})) == (pichau_rule, kabum_rule)


def test_offer_catalog_has_no_pix_rules_by_default() -> None:
    assert InMemoryOfferCatalog([], []).pix_rules_for(frozenset({"Kabum"})) == ()


def test_offer_catalog_returns_the_failing_ones_among_the_requested_sources() -> None:
    catalog = InMemoryOfferCatalog([], [], failing_sources=["Pichau", "Terabyte"])

    assert catalog.failing_sources_for(frozenset({"Kabum", "Pichau"})) == {"Pichau"}
    assert catalog.failing_sources_for(frozenset()) == frozenset()


def test_offer_catalog_has_no_failing_sources_by_default() -> None:
    assert InMemoryOfferCatalog([], []).failing_sources_for(frozenset({"Kabum"})) == frozenset()


def test_offer_catalog_returns_the_review_count_it_was_given_and_0_by_default() -> None:
    products = frozenset({ProductId("ssd")})

    assert InMemoryOfferCatalog([], [], listings_awaiting_review=2).listings_awaiting_review_for(products) == 2
    assert InMemoryOfferCatalog([], []).listings_awaiting_review_for(products) == 0


def a_coupon(code: str, group: OrderGroup) -> Coupon:
    return Coupon(CouponCode(code), group, AmountOff(Money.of("50.00")))


def test_coupon_catalog_returns_the_coupons_of_the_requested_groups_in_insertion_order() -> None:
    pichau_coupon = a_coupon("PICHAU50", PICHAU)
    terabyte_coupon = a_coupon("TERA50", TERABYTE)
    kabum_coupon = a_coupon("TATU50", KABUM)
    catalog = InMemoryCouponCatalog([pichau_coupon, terabyte_coupon, kabum_coupon])

    assert catalog.coupons_for(frozenset({KABUM, PICHAU}), NOW) == (pichau_coupon, kabum_coupon)
    assert catalog.coupons_for(frozenset({OrderGroup("Mercado Livre", "XYZ")}), NOW) == ()


def test_coupon_catalog_returns_the_price_bases_of_the_requested_sources_in_insertion_order() -> None:
    pichau_base = CouponPriceBaseRule("Pichau", CouponPriceBase.PIX_PRICE)
    terabyte_base = CouponPriceBaseRule("Terabyte", CouponPriceBase.CARD_PRICE)
    kabum_base = CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)
    catalog = InMemoryCouponCatalog(coupon_price_bases=[pichau_base, terabyte_base, kabum_base])

    assert catalog.coupon_price_bases_for(frozenset({"Kabum", "Pichau"})) == (pichau_base, kabum_base)


def test_coupon_catalog_is_empty_by_default() -> None:
    catalog = InMemoryCouponCatalog()

    assert catalog.coupons_for(frozenset({KABUM}), NOW) == ()
    assert catalog.coupon_price_bases_for(frozenset({"Kabum"})) == ()


def test_cashback_catalog_returns_the_rules_of_the_requested_sources_in_insertion_order() -> None:
    pichau_meliuz = CashbackRule("Pichau", "Méliuz", CashbackKind.PORTAL, Decimal("2"))
    terabyte_meliuz = CashbackRule("Terabyte", "Méliuz", CashbackKind.PORTAL, Decimal("4"))
    kabum_program = CashbackRule("Kabum", "Kabum", CashbackKind.SOURCE_PROGRAM, Decimal("1"))
    catalog = InMemoryCashbackCatalog([pichau_meliuz, terabyte_meliuz, kabum_program])

    assert catalog.cashback_rules_for(frozenset({"Kabum", "Pichau"})) == (pichau_meliuz, kabum_program)
    assert catalog.cashback_rules_for(frozenset({"Mercado Livre"})) == ()


def test_cashback_catalog_is_empty_by_default() -> None:
    assert InMemoryCashbackCatalog().cashback_rules_for(frozenset({"Kabum"})) == ()


def test_shopping_list_repository_stores_by_id() -> None:
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("SSD", 1, ("ssd",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    repository = InMemoryShoppingListRepository()

    repository.add(created.value)

    assert repository.get(created.value.shopping_list_id) == created.value
    assert repository.get(ShoppingListId.new()) is None


def test_buy_plan_repository_stores_by_id() -> None:
    plan = a_plan(NOW)
    repository = InMemoryBuyPlanRepository()

    repository.add(plan)

    assert repository.get(plan.buy_plan_id) == plan
    assert repository.get(BuyPlanId.new()) is None


def test_buy_plan_repository_lists_newest_first_then_by_id_descending() -> None:
    lower_id = BuyPlanId(uuid.UUID(int=1))
    higher_id = BuyPlanId(uuid.UUID(int=2))
    oldest = a_plan(NOW - timedelta(days=1))
    tied_lower = a_plan(NOW, lower_id)
    tied_higher = a_plan(NOW, higher_id)
    repository = InMemoryBuyPlanRepository()
    for plan in (tied_lower, oldest, tied_higher):
        repository.add(plan)

    assert repository.list_all() == (tied_higher, tied_lower, oldest)


def test_coupon_catalog_ignores_the_planning_instant() -> None:
    coupon = a_coupon("TATU50", KABUM)
    catalog = InMemoryCouponCatalog([coupon])

    assert catalog.coupons_for(frozenset({KABUM}), NOW) == (coupon,)
    assert catalog.coupons_for(frozenset({KABUM}), NOW + timedelta(days=3650)) == (coupon,)
    assert catalog.coupons_for(frozenset({KABUM}), NOW - timedelta(days=3650)) == (coupon,)
