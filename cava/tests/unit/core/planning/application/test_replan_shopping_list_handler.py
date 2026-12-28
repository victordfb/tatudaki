from dataclasses import replace
from datetime import date, datetime, timedelta
from uuid import uuid7

from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ShoppingListReplanned,
    UnknownShoppingList,
)
from cava.core.planning.application.handlers.list_saved_shopping_lists_handler import ListSavedShoppingListsHandler
from cava.core.planning.application.handlers.replan_shopping_list_handler import ReplanShoppingListHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.application.queries.list_saved_shopping_lists import (
    ListSavedShoppingLists,
    SavedShoppingListView,
)
from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.offer import Offer, OfferId, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")


def an_offer(card_price: str, seen_at: datetime = NOW, product: str = "ryzen") -> Offer:
    return Offer(
        offer_id=OfferId(f"kabum-{product}-{card_price}"),
        product_id=ProductId(product),
        order_group=KABUM,
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of(card_price)}),
        stock=None,
        per_customer_limit=None,
        seen_at=seen_at,
        expected_arrival=None,
    )


class FirstOfferSolver:
    """Buys the line from the first offer it is given, and records what it was asked."""

    def __init__(self, outcome: Result[PlanSolution, SolverGaveUp] | None = None) -> None:
        self.outcome = outcome
        self.problems: list[PlanProblem] = []
        self.limits: list[timedelta] = []

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        self.problems.append(problem)
        self.limits.append(time_limit)
        if self.outcome is not None:
            return self.outcome
        offer = problem.offers[0]
        return Ok(PlanSolution((Allocation(1, offer.offer_id, PaymentMethod.CARD, Quantity(1)),), proven_optimal=True))


def a_saved_list(deadline: date | None = None, mode: PlanningMode = PlanningMode.PURCHASE) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Upgrade",
        mode,
        [LineDraft("Ryzen", 1, ("ryzen",), False, ("ref",))],
        NOW - timedelta(days=1),
        deadline=deadline,
    )
    assert isinstance(created, Ok)
    return created.value


class Fixture:
    def __init__(
        self,
        offers: tuple[Offer, ...] = (),
        shipping: tuple[ShippingRule, ...] = (ShippingRule(KABUM, Money.zero()),),
        solver: FirstOfferSolver | None = None,
    ) -> None:
        self.shopping_lists = InMemoryShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.solver = solver or FirstOfferSolver()
        planner = ShoppingListPlanner(
            InMemoryOfferCatalog(offers, shipping), InMemoryCouponCatalog(), InMemoryCashbackCatalog(), self.solver
        )
        self.handler = ReplanShoppingListHandler(self.shopping_lists, self.buy_plans, planner, FakeClock(NOW))


def test_an_unknown_list_is_an_error() -> None:
    fixture = Fixture()
    unknown = uuid7()

    assert fixture.handler.handle(ReplanShoppingList(unknown)) == Err(UnknownShoppingList(unknown))
    assert UnknownShoppingList(unknown).message == f"unknown shopping list: {unknown}"
    assert fixture.buy_plans.list_all() == ()


def test_a_replan_saves_one_new_plan_for_the_same_list_and_leaves_the_list_unchanged() -> None:
    fixture = Fixture((an_offer("100.00"),))
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    result = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert isinstance(result, Ok)
    replanned: ShoppingListReplanned = result.value
    assert replanned.shopping_list_id == shopping_list.shopping_list_id.value
    assert (replanned.pay_now, replanned.real_total, replanned.is_complete, replanned.proven_optimal) == (
        Money.of("100.00"),
        Money.of("100.00"),
        True,
        True,
    )
    [plan] = fixture.buy_plans.list_all()
    assert plan.buy_plan_id == BuyPlanId(replanned.buy_plan_id)
    assert plan.shopping_list_id == shopping_list.shopping_list_id
    assert plan.created_at == NOW
    assert fixture.shopping_lists.list_all() == (shopping_list,)
    assert fixture.shopping_lists.get(shopping_list.shopping_list_id) == shopping_list


def test_a_second_replan_adds_a_second_plan_for_the_same_list() -> None:
    fixture = Fixture((an_offer("100.00"),))
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    first = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))
    second = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    assert first.value.buy_plan_id != second.value.buy_plan_id
    plans = fixture.buy_plans.list_all()
    assert len(plans) == 2
    assert {plan.shopping_list_id for plan in plans} == {shopping_list.shopping_list_id}
    assert len(fixture.shopping_lists.list_all()) == 1


def test_a_replan_never_uses_stale_offers() -> None:
    stale = an_offer("100.00", seen_at=NOW - timedelta(days=3))
    fixture = Fixture((stale,))
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    result = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert isinstance(result, Ok)
    assert result.value.is_complete is False
    assert result.value.pay_now == Money.zero()
    assert fixture.solver.problems == []
    [plan] = fixture.buy_plans.list_all()
    assert [line.reason.value for line in plan.unfulfillable_lines] == ["only_stale_offers"]


def test_a_replan_uses_the_data_of_this_moment_and_the_shared_time_limit() -> None:
    fixture = Fixture((an_offer("100.00"),))
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert fixture.solver.limits == [SOLVER_TIME_LIMIT]
    [problem] = fixture.solver.problems
    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-ryzen-100.00"]


def test_the_deadline_of_the_list_is_the_deadline_of_the_replan() -> None:
    fixture = Fixture((an_offer("100.00"),))
    deadline = date(2026, 12, 30)
    shopping_list = a_saved_list(deadline=deadline)
    fixture.shopping_lists.add(shopping_list)

    fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    [plan] = fixture.buy_plans.list_all()
    assert plan.deadline == deadline


def test_a_missing_shipping_fee_is_an_error_and_no_plan_is_saved() -> None:
    fixture = Fixture((an_offer("100.00"),), shipping=())
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    result = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert result == Err(MissingShippingFees(("Kabum",)))
    assert fixture.buy_plans.list_all() == ()


def test_a_solver_that_gives_up_is_a_planning_failure_and_no_plan_is_saved() -> None:
    fixture = Fixture((an_offer("100.00"),), solver=FirstOfferSolver(Err(SolverGaveUp("time_limit"))))
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    result = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert result == Err(PlanningFailed("time_limit"))
    assert fixture.buy_plans.list_all() == ()


def test_a_list_without_offers_is_replanned_as_an_incomplete_plan() -> None:
    fixture = Fixture()
    shopping_list = a_saved_list()
    fixture.shopping_lists.add(shopping_list)

    result = fixture.handler.handle(ReplanShoppingList(shopping_list.shopping_list_id.value))

    assert isinstance(result, Ok)
    assert (result.value.is_complete, result.value.real_total) == (False, Money.zero())


def test_the_saved_lists_are_the_newest_purchase_list_of_each_name_newest_first_with_product_ids() -> None:
    repository = InMemoryShoppingListRepository()
    older = a_saved_list()
    newest = replace(a_saved_list(), name=" upgrade ", created_at=NOW)
    quote = replace(a_saved_list(mode=PlanningMode.QUOTE), name="Store request")
    for each in (older, newest, quote):
        repository.add(each)

    result = ListSavedShoppingListsHandler(repository).handle(ListSavedShoppingLists())

    assert result == Ok((SavedShoppingListView(newest.shopping_list_id.value, " upgrade ", ("ryzen",)),))
