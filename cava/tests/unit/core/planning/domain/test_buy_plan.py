from datetime import datetime

import pytest

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId, PlannedItem, SourceOrder
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
CARD = PaymentMethod.CARD
PIX = PaymentMethod.PIX


def an_offer(
    offer_id: str,
    product: str,
    group: OrderGroup,
    prices: dict[PaymentMethod, str],
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price) for method, price in prices.items()}),
        stock=stock,
        per_customer_limit=per_customer_limit,
        seen_at=NOW,
        expected_arrival=None,
    )


def a_shopping_list(*drafts: LineDraft) -> ShoppingList:
    result = ShoppingList.create(ShoppingListId.new(), "Ryzen split", PlanningMode.PURCHASE, drafts, NOW)
    assert isinstance(result, Ok)
    return result.value


def a_problem(shopping_list: ShoppingList, offers: list[Offer], rules: list[ShippingRule]) -> PlanProblem:
    result = PlanProblem.build(shopping_list.lines, offers, rules)
    assert isinstance(result, Ok)
    return result.value


def allocate(line_number: int, offer_id: str, units: int, method: PaymentMethod = CARD) -> Allocation:
    return Allocation(line_number, OfferId(offer_id), method, Quantity(units))


def plan_of(shopping_list: ShoppingList, problem: PlanProblem, *allocations: Allocation) -> BuyPlan:
    return BuyPlan.from_solution(BuyPlanId.new(), shopping_list, problem, PlanSolution(allocations, True), NOW)


@pytest.fixture
def ryzen_split() -> tuple[ShoppingList, PlanProblem]:
    shopping_list = a_shopping_list(LineDraft("Ryzen 5 7600", 3, ("ryzen-5-7600",), False, ("ref-a", "ref-b")))
    offers = [
        an_offer("kabum-ryzen-5-7600", "ryzen-5-7600", KABUM, {CARD: "1049.00"}, per_customer_limit=2),
        an_offer("pichau-ryzen-5-7600", "ryzen-5-7600", PICHAU, {CARD: "1079.00"}, stock=10),
    ]
    rules = [ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero())]
    return shopping_list, a_problem(shopping_list, offers, rules)


def test_per_customer_limit_split_pays_3177_across_two_orders(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    plan = plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 1), allocate(1, "kabum-ryzen-5-7600", 2))

    assert plan.pay_now == Money.of("3177.00")
    assert plan.shopping_list_id == shopping_list.shopping_list_id
    assert plan.created_at == NOW
    assert [order.order_group for order in plan.source_orders] == [KABUM, PICHAU]
    assert plan.source_orders[0].items == (
        PlannedItem(
            line_number=1,
            line_label="Ryzen 5 7600",
            product_id=ProductId("ryzen-5-7600"),
            offer_id=OfferId("kabum-ryzen-5-7600"),
            payment_method=CARD,
            quantity=Quantity(2),
            unit_price=Money.of("1049.00"),
            refs=("ref-a", "ref-b"),
        ),
    )
    assert plan.source_orders[0].subtotal == Money.of("2098.00")
    assert plan.source_orders[1].total == Money.of("1079.00")


def test_two_lines_at_one_group_make_one_order_charging_shipping_once() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00"}),
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {CARD: "30.00"}),
    ]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.of("25.00"))])

    plan = plan_of(shopping_list, problem, allocate(2, "kabum-cabo-sata", 1), allocate(1, "kabum-ssd-1tb", 1))

    assert len(plan.source_orders) == 1
    order = plan.source_orders[0]
    assert order.shipping == Money.of("25.00")
    assert [item.line_label for item in order.items] == ["SSD 1TB", "Cabo SATA"]
    assert order.subtotal == Money.of("310.00")
    assert order.total == Money.of("335.00")
    assert plan.pay_now == Money.of("335.00")


def test_orders_are_sorted_by_group_and_items_by_line_and_offer() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD", 4, ("ssd",), False, ()), LineDraft("Cabo", 1, ("cabo",), False, ())
    )
    marketplace_seller = OrderGroup("Mercado Livre", "XYZ")
    marketplace_itself = OrderGroup("Mercado Livre")
    offers = [
        an_offer("ml-xyz-ssd", "ssd", marketplace_seller, {CARD: "10.00"}),
        an_offer("ml-ssd", "ssd", marketplace_itself, {CARD: "11.00", PIX: "10.50"}),
        an_offer("b-ml-cabo", "cabo", marketplace_itself, {CARD: "5.00"}),
        an_offer("a-ml-ssd", "ssd", marketplace_itself, {CARD: "12.00"}),
    ]
    rules = [ShippingRule(marketplace_seller, Money.of("7.00")), ShippingRule(marketplace_itself, Money.zero())]
    problem = a_problem(shopping_list, offers, rules)

    plan = plan_of(
        shopping_list,
        problem,
        allocate(2, "b-ml-cabo", 1),
        allocate(1, "ml-xyz-ssd", 1),
        allocate(1, "ml-ssd", 2),
        allocate(1, "a-ml-ssd", 1),
    )

    assert [order.order_group for order in plan.source_orders] == [marketplace_itself, marketplace_seller]
    assert [(item.line_number, item.offer_id.value, item.payment_method) for item in plan.source_orders[0].items] == [
        (1, "a-ml-ssd", CARD),
        (1, "ml-ssd", CARD),
        (2, "b-ml-cabo", CARD),
    ]
    assert plan.source_orders[1].shipping == Money.of("7.00")
    assert plan.pay_now == Money.of("56.00")


def test_unknown_line_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="unknown line 2"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 3), allocate(2, "pichau-ryzen-5-7600", 1))


def test_unknown_offer_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="unknown offer terabyte"):
        plan_of(shopping_list, problem, allocate(1, "terabyte", 3))


def test_method_without_price_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="no pix price"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 3, PIX))


def test_uncovered_demand_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="BR-BP-1"):
        plan_of(shopping_list, problem, allocate(1, "pichau-ryzen-5-7600", 2))


def test_offer_capacity_overrun_is_rejected(ryzen_split: tuple[ShoppingList, PlanProblem]) -> None:
    shopping_list, problem = ryzen_split

    with pytest.raises(ValueError, match="BR-BP-3"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ryzen-5-7600", 3))


def test_source_order_needs_items() -> None:
    with pytest.raises(ValueError, match="no items"):
        SourceOrder(KABUM, (), Money.zero())


def test_buy_plan_ids_are_uuid7() -> None:
    assert BuyPlanId.new().value.version == 7


def test_a_solution_paying_one_order_with_two_methods_is_rejected() -> None:
    shopping_list = a_shopping_list(
        LineDraft("SSD 1TB", 1, ("ssd-1tb",), False, ()), LineDraft("Cabo SATA", 1, ("cabo-sata",), False, ())
    )
    offers = [
        an_offer("kabum-ssd-1tb", "ssd-1tb", KABUM, {CARD: "280.00", PIX: "260.00"}),
        an_offer("kabum-cabo-sata", "cabo-sata", KABUM, {CARD: "30.00"}),
    ]
    problem = a_problem(shopping_list, offers, [ShippingRule(KABUM, Money.zero())])

    with pytest.raises(ValueError, match="BR-BP-7"):
        plan_of(shopping_list, problem, allocate(1, "kabum-ssd-1tb", 1, PIX), allocate(2, "kabum-cabo-sata", 1))


def a_planned_item(offer_id: str, method: PaymentMethod) -> PlannedItem:
    return PlannedItem(1, "SSD", ProductId("ssd"), OfferId(offer_id), method, Quantity(1), Money.of("10.00"), ())


def test_source_order_cannot_mix_payment_methods() -> None:
    items = (a_planned_item("kabum-ssd", CARD), a_planned_item("kabum-ssd-pro", PIX))

    with pytest.raises(ValueError, match=r"mixes payment methods \['card', 'pix'\] \(BR-BP-7\)"):
        SourceOrder(KABUM, items, Money.zero())


def test_source_order_payment_method_is_the_one_its_items_share() -> None:
    items = (a_planned_item("kabum-ssd", PIX), a_planned_item("kabum-ssd-pro", PIX))

    assert SourceOrder(KABUM, items, Money.zero()).payment_method is PIX
