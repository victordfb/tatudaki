import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest

from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.planning.application.commands.replan_remaining import (
    NothingRecorded,
    NothingRemaining,
    NotToBuy,
    RemainingReplanned,
    ReplanListNotFound,
    ReplanRemaining,
    ReplanRemainingError,
)
from cava.core.planning.application.handlers.replan_remaining_handler import ReplanRemainingHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.application.ports.recorded_purchases import (
    PurchaseListState,
    PurchaseTracking,
    RecordedOrder,
)
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.coupon import AmountOff, Coupon, CouponCode, CouponVerification
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.purchasing_world import NOW, a_buy_plan, a_planned_item, a_source_order, an_extra, sao_paulo

KABUM, PICHAU, TERABYTE = OrderGroup("Kabum"), OrderGroup("Pichau"), OrderGroup("Terabyte")
CARD = PaymentMethod.CARD


def an_offer(offer_id: str, product: str, group: OrderGroup, price: str, seen_at: datetime = NOW) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices={CARD: Money.of(price)},  # type: ignore[arg-type]
        stock=None,
        per_customer_limit=None,
        seen_at=seen_at,
        expected_arrival=None,
    )


OFFERS = (
    an_offer("kabum-cpu", "cpu", KABUM, "1000.00"),
    an_offer("pichau-ram", "ram", PICHAU, "250.00"),
    an_offer("tera-ssd", "ssd", TERABYTE, "400.00"),
)
SHIPPING = tuple(ShippingRule(group, Money.of("10.00")) for group in (KABUM, PICHAU, TERABYTE))
DRAFTS = (
    LineDraft("CPU", 1, ("cpu",), False, ("r-cpu",)),
    LineDraft("RAM", 4, ("ram",), False, ("r-ram",)),
    LineDraft("SSD", 2, ("ssd",), False, ("r-ssd",)),
)


class SpySolver:
    """Buys each line in full from the first offer that serves it and keeps every problem it was given."""

    def __init__(self, outcome: Result[PlanSolution, SolverGaveUp] | None = None, proven: bool = True) -> None:
        self.outcome = outcome
        self.proven = proven
        self.problems: list[PlanProblem] = []

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        self.problems.append(problem)
        if self.outcome is not None:
            return self.outcome
        allocations = []
        for line in problem.lines:
            offer = next(offer for offer in problem.offers if line.accepts(offer))
            allocations.append(Allocation(line.line_number, offer.offer_id, CARD, line.quantity))
        return Ok(PlanSolution(tuple(allocations), proven_optimal=self.proven))


@dataclass
class FakeRecorded:
    state: PurchaseListState = PurchaseListState.TO_BUY
    orders: list[RecordedOrder] = field(default_factory=list)

    def tracking_of(self, shopping_list_id: ShoppingListId) -> PurchaseTracking:
        return PurchaseTracking(self.state, bool(self.orders), tuple(self.orders))


class Fixture:
    def __init__(
        self,
        *,
        solver: SpySolver | None = None,
        shipping: tuple[ShippingRule, ...] = SHIPPING,
        coupons: tuple[Coupon, ...] = (),
        drafts: tuple[LineDraft, ...] = DRAFTS,
    ) -> None:
        self.solver = solver or SpySolver()
        self.shopping_lists = InMemoryShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.recorded = FakeRecorded()
        created = ShoppingList.create(ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, drafts, sao_paulo(1))
        assert isinstance(created, Ok)
        self.shopping_list = created.value
        self.shopping_lists.add(self.shopping_list)
        self.order_cpu = a_source_order(
            KABUM, a_planned_item(1, "kabum-cpu", "cpu", 1, "1000.00", label="CPU"), shipping="30.00"
        )
        self.order_ram = a_source_order(
            PICHAU, a_planned_item(2, "pichau-ram", "ram", 4, "250.00", label="RAM"), shipping="20.00"
        )
        self.order_ssd = a_source_order(
            TERABYTE, a_planned_item(3, "tera-ssd", "ssd", 2, "400.00", label="SSD"), shipping="10.00"
        )
        self.v2 = a_buy_plan(
            self.shopping_list.shopping_list_id,
            sao_paulo(21),
            self.order_cpu,
            self.order_ram,
            self.order_ssd,
            data_as_of=sao_paulo(21, 8),
        )
        self.buy_plans.add(self.v2)
        planner = ShoppingListPlanner(
            InMemoryOfferCatalog(OFFERS, shipping),
            InMemoryCouponCatalog(coupons),
            InMemoryCashbackCatalog(),
            self.solver,
        )
        self.clock = FakeClock(NOW)
        self.handler = ReplanRemainingHandler(self.shopping_lists, self.buy_plans, self.recorded, planner, self.clock)

    @property
    def list_id(self) -> uuid.UUID:
        return self.shopping_list.shopping_list_id.value

    def record(self, plan: BuyPlan, order_number: int, *codes: str) -> None:
        self.recorded.orders.append(RecordedOrder(plan.buy_plan_id, order_number, tuple(codes)))

    def replan(self, include_stale: bool = False) -> Result[RemainingReplanned, ReplanRemainingError]:
        return self.handler.handle(ReplanRemaining(self.list_id, include_stale))

    def latest(self) -> BuyPlan:
        return self.buy_plans.list_for(self.shopping_list.shopping_list_id)[-1]


def test_order_one_stays_exactly_as_planned_and_the_solver_gets_only_the_lines_of_orders_two_and_three() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)

    result = fixture.replan()

    assert isinstance(result, Ok)
    [problem] = fixture.solver.problems
    assert [(line.line_number, line.label, line.quantity.units, line.refs) for line in problem.lines] == [
        (1, "RAM", 4, ("r-ram",)),
        (2, "SSD", 2, ("r-ssd",)),
    ]
    v3 = fixture.latest()
    assert v3.buy_plan_id.value == result.value.buy_plan_id
    assert v3.buy_plan_id != fixture.v2.buy_plan_id
    assert v3.source_orders[0] == fixture.v2.source_orders[0]
    assert [(item.line_number, item.line_label) for order in v3.source_orders[1:] for item in order.items] == [
        (2, "RAM"),
        (3, "SSD"),
    ]
    assert [item.refs for order in v3.source_orders[1:] for item in order.items] == [("r-ram",), ("r-ssd",)]
    assert len(fixture.buy_plans.list_for(fixture.shopping_list.shopping_list_id)) == 2
    assert fixture.buy_plans.get(fixture.v2.buy_plan_id) == fixture.v2


def test_the_result_counts_fixed_and_new_orders_and_the_totals_of_the_whole_plan() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)

    result = fixture.replan()

    assert isinstance(result, Ok)
    assert (result.value.fixed_orders, result.value.new_orders) == (1, 2)
    assert result.value.shopping_list_id == fixture.list_id
    assert result.value.pay_now == Money.of("1030.00") + Money.of("1010.00") + Money.of("810.00")
    assert result.value.real_total == result.value.pay_now - result.value.cashback
    assert (result.value.is_complete, result.value.deadline_met, result.value.proven_optimal) == (True, None, True)


def test_a_line_bought_in_part_is_asked_for_what_is_left() -> None:
    fixture = Fixture()
    partly = a_buy_plan(
        fixture.shopping_list.shopping_list_id,
        sao_paulo(22),
        a_source_order(PICHAU, a_planned_item(2, "pichau-ram", "ram", 3, "250.00", label="RAM"), shipping="20.00"),
        fixture.order_cpu,
        fixture.order_ssd,
        data_as_of=sao_paulo(22, 8),
    )
    fixture.buy_plans.add(partly)
    fixture.record(partly, 1)

    assert isinstance(fixture.replan(), Ok)

    [problem] = fixture.solver.problems
    assert [(line.line_number, line.label, line.quantity.units) for line in problem.lines] == [
        (1, "CPU", 1),
        (2, "RAM", 1),
        (3, "SSD", 2),
    ]


def test_the_saved_plan_maps_a_partly_bought_line_back_to_its_number() -> None:
    fixture = Fixture()
    partly = a_buy_plan(
        fixture.shopping_list.shopping_list_id,
        sao_paulo(22),
        a_source_order(PICHAU, a_planned_item(2, "pichau-ram", "ram", 3, "250.00", label="RAM")),
        fixture.order_cpu,
        fixture.order_ssd,
    )
    fixture.buy_plans.add(partly)
    fixture.record(partly, 1)

    fixture.replan()

    v3 = fixture.latest()
    bought = [(item.line_number, item.quantity.units) for order in v3.source_orders for item in order.items]
    assert bought == [(2, 3), (1, 1), (2, 1), (3, 2)]


def test_the_extra_units_cap_of_a_line_is_lowered_by_the_extras_the_recorded_orders_took() -> None:
    drafts = (LineDraft("RAM", 3, ("ram",), False, ("r-ram",), extra_units_cap=3), DRAFTS[2])
    fixture = Fixture(drafts=drafts)
    bought = a_source_order(
        PICHAU,
        a_planned_item(1, "pichau-ram", "ram", 2, "250.00", label="RAM"),
        extras=(an_extra(1, "pichau-ram", "ram", 2, "250.00", label="RAM"),),
    )
    plan = a_buy_plan(fixture.shopping_list.shopping_list_id, sao_paulo(22), bought, fixture.order_ssd)
    fixture.buy_plans.add(plan)
    fixture.record(plan, 1)

    assert isinstance(fixture.replan(), Ok)

    [problem] = fixture.solver.problems
    ram, ssd = problem.lines
    assert (ram.label, ram.quantity.units, ram.extra_units_cap) == ("RAM", 1, 1)  # 3 - 2 extra units bought
    assert ssd.label == "SSD"


def test_a_single_use_coupon_of_a_recorded_purchase_is_not_offered_again_but_a_multi_use_one_is() -> None:
    def coupon(code: str, group: OrderGroup, *, multi_use: bool = False) -> Coupon:
        return Coupon(
            CouponCode(code),
            group,
            AmountOff(Money.of("50.00")),
            multi_use=multi_use,
            verification=CouponVerification.VERIFIED,
        )

    fixture = Fixture(
        coupons=(
            coupon("TATU10", PICHAU),
            coupon("MULTI", PICHAU, multi_use=True),
            coupon("OTHER", PICHAU),
            coupon("TATU10", TERABYTE),
        )
    )
    partly = a_buy_plan(
        fixture.shopping_list.shopping_list_id,
        sao_paulo(22),
        a_source_order(PICHAU, a_planned_item(2, "pichau-ram", "ram", 3, "250.00", label="RAM")),
        fixture.order_cpu,
        fixture.order_ssd,
    )
    fixture.buy_plans.add(partly)
    fixture.record(partly, 1, "TATU10", "MULTI")

    assert isinstance(fixture.replan(), Ok)

    [problem] = fixture.solver.problems
    offered = {(coupon.order_group.source, coupon.code.value) for coupon in problem.coupons}
    assert offered == {("Pichau", "MULTI"), ("Pichau", "OTHER"), ("Terabyte", "TATU10")}


def test_a_new_order_at_a_source_that_has_a_recorded_order_pays_its_own_shipping() -> None:
    drafts = (DRAFTS[2], LineDraft("SSD 2", 1, ("ssd",), False, ("r-ssd2",)))
    other = Fixture(drafts=drafts)
    bought = a_source_order(TERABYTE, a_planned_item(1, "tera-ssd", "ssd", 2, "400.00", label="SSD"), shipping="10.00")
    plan = a_buy_plan(other.shopping_list.shopping_list_id, sao_paulo(22), bought)
    other.buy_plans.add(plan)
    other.record(plan, 1)

    result = other.replan()

    assert isinstance(result, Ok)
    v3 = other.latest()
    new_order = v3.source_orders[1]
    assert (new_order.order_group, new_order.shipping) == (TERABYTE, Money.of("10.00"))
    assert v3.source_orders[0].shipping == Money.of("10.00")
    assert [item.line_number for item in new_order.items] == [2]


def test_the_saved_plan_takes_its_deadline_from_the_list_and_none_of_the_baselines() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)

    fixture.replan()

    v3 = fixture.latest()
    assert v3.deadline == fixture.shopping_list.deadline
    assert (v3.single_store, v3.cheapest_per_item_total) == (None, None)
    assert v3.created_at == NOW
    assert v3.data_as_of == sao_paulo(21, 8)  # the older of the fixed plan and the new solve
    assert v3.uses_stale_data is False


def test_the_proven_optimal_flag_is_the_new_solves() -> None:
    fixture = Fixture(solver=SpySolver(proven=False))
    fixture.record(fixture.v2, 1)

    result = fixture.replan()

    assert isinstance(result, Ok)
    assert result.value.proven_optimal is False
    assert fixture.latest().proven_optimal is False


def test_repeating_it_while_nothing_changed_adds_another_version() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)

    fixture.replan()
    fixture.clock.advance(timedelta(minutes=1))
    fixture.replan()

    assert len(fixture.buy_plans.list_for(fixture.shopping_list.shopping_list_id)) == 3


def test_recording_another_order_and_asking_again_keeps_every_recorded_order_fixed() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)
    first = fixture.replan()
    assert isinstance(first, Ok)
    v3 = fixture.latest()
    fixture.clock.advance(timedelta(days=1))
    fixture.record(v3, 2)

    second = fixture.replan()

    assert isinstance(second, Ok)
    v4 = fixture.latest()
    assert v4.source_orders[:2] == (fixture.order_cpu, v3.source_orders[1])
    assert (second.value.fixed_orders, second.value.new_orders) == (2, 1)
    assert fixture.solver.problems[-1].lines[0].label == "SSD"
    assert [item.line_number for item in v4.source_orders[2].items] == [3]


def test_an_unknown_list_is_an_error_and_nothing_is_saved() -> None:
    fixture = Fixture()
    unknown = uuid.uuid7()

    result = fixture.handler.handle(ReplanRemaining(unknown))

    assert result == Err(ReplanListNotFound(unknown))
    assert len(fixture.buy_plans.list_all()) == 1
    assert str(unknown) in ReplanListNotFound(unknown).message


@pytest.mark.parametrize(
    ("state", "dismissed"), [(PurchaseListState.NOT_MARKED, False), (PurchaseListState.DISMISSED, True)]
)
def test_a_list_that_is_not_to_buy_is_refused(state: PurchaseListState, dismissed: bool) -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)
    fixture.recorded.state = state

    result = fixture.replan()

    assert result == Err(NotToBuy(fixture.list_id, dismissed=dismissed))
    assert fixture.solver.problems == []
    assert len(fixture.buy_plans.list_all()) == 1
    message = NotToBuy(fixture.list_id, dismissed=dismissed).message
    assert ("dismissed" in message) is dismissed


def test_nothing_recorded_asks_to_plan_again_instead() -> None:
    fixture = Fixture()

    result = fixture.replan()

    assert result == Err(NothingRecorded(fixture.list_id))
    assert fixture.solver.problems == []
    assert "plan it again" in NothingRecorded(fixture.list_id).message


def test_every_line_recorded_leaves_nothing_to_plan_and_nothing_is_saved() -> None:
    fixture = Fixture()
    for number in (1, 2, 3):
        fixture.record(fixture.v2, number)

    result = fixture.replan()

    assert result == Err(NothingRemaining(fixture.list_id))
    assert fixture.solver.problems == []
    assert len(fixture.buy_plans.list_all()) == 1
    assert str(fixture.list_id) in NothingRemaining(fixture.list_id).message


def test_a_remaining_group_without_a_shipping_fee_is_named() -> None:
    fixture = Fixture(shipping=(ShippingRule(KABUM, Money.zero()), ShippingRule(TERABYTE, Money.zero())))
    fixture.record(fixture.v2, 1)

    result = fixture.replan()

    assert result == Err(MissingShippingFees(("Pichau",)))
    assert len(fixture.buy_plans.list_all()) == 1


def test_a_solver_that_gives_up_fails_the_planning_and_nothing_is_saved() -> None:
    fixture = Fixture(solver=SpySolver(Err(SolverGaveUp("time limit"))))
    fixture.record(fixture.v2, 1)

    result = fixture.replan()

    assert isinstance(result, Err)
    assert isinstance(result.error, PlanningFailed)
    assert len(fixture.buy_plans.list_all()) == 1


def test_a_line_partly_bought_whose_rest_cannot_be_bought_now_fails_with_a_reason() -> None:
    fixture = Fixture()
    partly = a_buy_plan(
        fixture.shopping_list.shopping_list_id,
        sao_paulo(22),
        a_source_order(PICHAU, a_planned_item(2, "pichau-ram", "ram", 3, "250.00", label="RAM")),
        fixture.order_cpu,
        fixture.order_ssd,
    )
    fixture.buy_plans.add(partly)
    fixture.record(partly, 1)
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog([offer for offer in OFFERS if offer.product_id != ProductId("ram")], SHIPPING),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        SpySolver(),
    )
    handler = ReplanRemainingHandler(
        fixture.shopping_lists, fixture.buy_plans, fixture.recorded, planner, fixture.clock
    )

    result = handler.handle(ReplanRemaining(fixture.list_id))

    assert isinstance(result, Err)
    assert isinstance(result.error, PlanningFailed)
    assert "partly recorded" in result.error.reason
    assert len(fixture.buy_plans.list_all()) == 2


def test_a_recorded_order_that_its_plan_does_not_have_is_a_data_error() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 9)

    with pytest.raises(LookupError, match="does not exist"):
        fixture.replan()
    fixture.recorded.orders[:] = [RecordedOrder(BuyPlanId.new(), 1)]
    with pytest.raises(LookupError, match="does not exist"):
        fixture.replan()
    assert len(fixture.buy_plans.list_all()) == 1


def test_the_stale_flag_reaches_the_planner() -> None:
    fixture = Fixture()
    fixture.record(fixture.v2, 1)

    assert isinstance(fixture.replan(include_stale=True), Ok)

    assert ReplanRemaining(fixture.list_id).include_stale is False
