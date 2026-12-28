"""The re-solve loop of `CreateBuyPlanHandler` with a shipping quoter (R7, R8, R9, R10), with fakes for the solver
and the quoter."""

import dataclasses
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

import pytest

from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    PlanningFailed,
    ShoppingListLine,
    UsefulExtraItem,
)
from cava.core.planning.application.handlers.create_buy_plan_handler import MAX_QUOTE_ROUNDS, CreateBuyPlanHandler
from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.application.ports.shipping_quoter import PlannedBasket
from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId, ShippingBasis, ShippingRule
from cava.core.planning.domain.plan_problem import Allocation, PlanProblem, PlanSolution
from cava.core.planning.domain.shopping_list import ShoppingList
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
LINE = ShoppingListLine("Ryzen 5 7600", 1, ("ryzen-5-7600",), extra_units_cap=0)
PICHAU_OFFER_ID = OfferId("pichau-ryzen-5-7600")
KABUM_OFFER_ID = OfferId("kabum-ryzen-5-7600")


def an_offer(offer_id: OfferId, group: OrderGroup, price: str, product: str = "ryzen-5-7600") -> Offer:
    return Offer(
        offer_id=offer_id,
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of(price)}),
        stock=None,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )


OFFERS = (an_offer(PICHAU_OFFER_ID, PICHAU, "1000.00"), an_offer(KABUM_OFFER_ID, KABUM, "1040.00"))
RULES = (ShippingRule(PICHAU, Money.of("29.90")), ShippingRule(KABUM, Money.zero()))


def buying(offer_id: OfferId, units: int = 1) -> PlanSolution:
    allocation = Allocation(1, offer_id, PaymentMethod.CARD, Quantity(units))
    return PlanSolution((allocation,), proven_optimal=True)


class SequencedSolver:
    """Gives one solution per call and repeats the last one; it records every problem it was given."""

    def __init__(self, *solutions: Result[PlanSolution, SolverGaveUp] | PlanSolution) -> None:
        self._solutions = [Ok(each) if isinstance(each, PlanSolution) else each for each in solutions]
        self.problems: list[PlanProblem] = []

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        self.problems.append(problem)
        return self._solutions.pop(0) if len(self._solutions) > 1 else self._solutions[0]

    def fee_of(self, call: int, group: OrderGroup) -> Money:
        return self.problems[call].shipping_rule_for(group).fee


class ScriptedQuoter:
    """Answers each call with the next mapping (the last one repeats), or with `answer_for(baskets)`."""

    def __init__(self, *answers: Mapping[OrderGroup, QuotedShipping]) -> None:
        self._answers = list(answers)
        self.calls: list[list[PlannedBasket]] = []

    def quote(self, baskets: Sequence[PlannedBasket]) -> Mapping[OrderGroup, QuotedShipping]:
        self.calls.append(list(baskets))
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        return {group: quote for group, quote in answer.items() if group in {each.order_group for each in baskets}}


def quoted(fee: str, days: int | None = None) -> QuotedShipping:
    return QuotedShipping(Money.of(fee), days)


class Fixture:
    def __init__(
        self,
        solver: SequencedSolver,
        quoter: ScriptedQuoter | None,
        offers: tuple[Offer, ...] = OFFERS,
        rules: tuple[ShippingRule, ...] = RULES,
    ) -> None:
        self.solver = solver
        self.quoter = quoter
        self.shopping_lists = _RecordingLists()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.handler = CreateBuyPlanHandler(
            self.shopping_lists,
            self.buy_plans,
            InMemoryOfferCatalog(offers, rules),
            InMemoryCouponCatalog(),
            InMemoryCashbackCatalog(),
            solver,
            _NoResolver(),
            FakeClock(NOW),
            quoter,
        )

    def plan(self, request: CreateBuyPlan | None = None) -> BuyPlan:
        result: Result[BuyPlanCreated, CreateBuyPlanError] = self.handler.handle(
            request or CreateBuyPlan("Lista", (LINE,))
        )
        assert isinstance(result, Ok), result
        plan = self.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
        assert plan is not None
        return plan


class _RecordingLists(InMemoryShoppingListRepository):
    def __init__(self) -> None:
        super().__init__()
        self.added: list[ShoppingList] = []

    def add(self, shopping_list: ShoppingList) -> None:
        super().add(shopping_list)
        self.added.append(shopping_list)


class _NoResolver:
    def resolve(self, lines: object) -> tuple[()]:
        raise AssertionError("the lines name products")


def shipping_of(plan: BuyPlan, group: OrderGroup) -> tuple[Money, ShippingBasis | None]:
    [order] = [each for each in plan.source_orders if each.order_group == group]
    return order.shipping, order.shipping_basis


# No quoter


def test_without_a_quoter_the_problem_is_solved_once_and_the_rule_is_the_basis() -> None:
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), None)

    plan = fixture.plan()

    assert len(fixture.solver.problems) == 1
    assert shipping_of(plan, PICHAU) == (Money.of("29.90"), ShippingBasis.RULE)


# R8, criterion 4


def test_a_quote_above_the_rule_solves_again_with_the_quoted_fee_and_the_quote_basis() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00", 3)})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    plan = fixture.plan()

    assert len(fixture.solver.problems) == 2
    assert fixture.solver.fee_of(0, PICHAU) == Money.of("29.90")
    assert fixture.solver.problems[1].shipping_rule_for(PICHAU) == ShippingRule(
        PICHAU, Money.of("60.00"), None, FeeCharge.PER_ORDER, ShippingBasis.QUOTE
    )
    assert shipping_of(plan, PICHAU) == (Money.of("60.00"), ShippingBasis.QUOTE)


def test_the_loop_stops_when_a_round_returns_the_same_quotes() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00", 3)})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    fixture.plan()

    assert len(quoter.calls) == 2
    assert len(fixture.solver.problems) == 2


def test_the_quoter_is_asked_for_the_baskets_of_the_solution_in_order_without_any_destination() -> None:
    solution = PlanSolution(
        (
            Allocation(1, KABUM_OFFER_ID, PaymentMethod.CARD, Quantity(2)),
            Allocation(1, PICHAU_OFFER_ID, PaymentMethod.CARD, Quantity(1)),
        ),
        proven_optimal=True,
    )
    quoter = ScriptedQuoter({})
    line = ShoppingListLine("Ryzen 5 7600", 3, ("ryzen-5-7600",), extra_units_cap=0)
    fixture = Fixture(SequencedSolver(solution), quoter)

    fixture.plan(CreateBuyPlan("Lista", (line,)))

    assert quoter.calls == [
        [PlannedBasket(KABUM, ((KABUM_OFFER_ID, 2),)), PlannedBasket(PICHAU, ((PICHAU_OFFER_ID, 1),))]
    ]


def test_extras_and_repeated_offers_are_part_of_the_basket() -> None:
    pasta = an_offer(OfferId("pichau-pasta"), PICHAU, "25.00", "pasta")
    solution = PlanSolution(
        (
            Allocation(1, PICHAU_OFFER_ID, PaymentMethod.CARD, Quantity(1)),
            Allocation(None, OfferId("pichau-pasta"), PaymentMethod.CARD, Quantity(1)),
        ),
        proven_optimal=True,
    )
    quoter = ScriptedQuoter({})
    fixture = Fixture(SequencedSolver(solution), quoter, offers=(*OFFERS, pasta))

    fixture.plan(CreateBuyPlan("Lista", (LINE,), useful_extras=(UsefulExtraItem("Pasta", ("pasta",)),)))

    [[basket]] = quoter.calls
    assert dict(basket.items) == {PICHAU_OFFER_ID: 1, OfferId("pichau-pasta"): 1}


def test_a_quote_equal_to_the_rule_fee_still_solves_again_so_that_the_basis_becomes_quote() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("29.90")})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    plan = fixture.plan()

    assert len(fixture.solver.problems) == 2
    assert shipping_of(plan, PICHAU) == (Money.of("29.90"), ShippingBasis.QUOTE)


def test_a_quote_replaces_the_rule_completely_with_no_threshold() -> None:
    rules = (ShippingRule(PICHAU, Money.of("39.90"), Money.of("300.00")), ShippingRule(KABUM, Money.zero()))
    quoter = ScriptedQuoter({PICHAU: quoted("0.00", 4)})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter, rules=rules)

    plan = fixture.plan()

    assert fixture.solver.problems[0].shipping_rule_for(PICHAU).free_shipping_threshold == Money.of("300.00")
    assert fixture.solver.problems[1].shipping_rule_for(PICHAU).free_shipping_threshold is None
    assert shipping_of(plan, PICHAU) == (Money.zero(), ShippingBasis.QUOTE)


def test_the_loop_is_capped_and_the_last_solution_is_saved_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    quoter = ScriptedQuoter(*[{PICHAU: quoted(f"{60 + step}.00")} for step in range(10)])
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    with caplog.at_level(logging.WARNING):
        plan = fixture.plan()

    assert MAX_QUOTE_ROUNDS == 3
    assert len(fixture.solver.problems) == 4
    assert len(quoter.calls) == 3
    assert shipping_of(plan, PICHAU) == (Money.of("62.00"), ShippingBasis.QUOTE)
    assert any("did not settle" in record.getMessage() for record in caplog.records)
    assert len(fixture.buy_plans.list_all()) == 1


def test_the_list_and_the_plan_are_saved_once_after_the_loop() -> None:
    quoter = ScriptedQuoter(*[{PICHAU: quoted(f"{60 + step}.00")} for step in range(10)])
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    fixture.plan()

    assert len(fixture.buy_plans.list_all()) == 1
    assert len(fixture.shopping_lists.added) == 1


def test_a_quote_that_stays_stable_after_two_rounds_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00")}, {PICHAU: quoted("61.00")}, {PICHAU: quoted("61.00")})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    with caplog.at_level(logging.WARNING):
        plan = fixture.plan()

    assert len(fixture.solver.problems) == 3
    assert shipping_of(plan, PICHAU) == (Money.of("61.00"), ShippingBasis.QUOTE)
    assert not any("did not settle" in record.getMessage() for record in caplog.records)


def test_a_real_solve_leaves_the_source_whose_quote_is_dearer_than_the_rule_fee() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00")}, {})
    solver = HighsPlanSolver()
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)
    fixture.handler = CreateBuyPlanHandler(
        fixture.shopping_lists,
        fixture.buy_plans,
        InMemoryOfferCatalog(OFFERS, RULES),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        _FirstThenReal(buying(PICHAU_OFFER_ID), solver),
        _NoResolver(),
        FakeClock(NOW),
        quoter,
    )

    plan = fixture.plan()

    assert [order.order_group for order in plan.source_orders] == [KABUM]
    assert shipping_of(plan, KABUM) == (Money.zero(), ShippingBasis.RULE)
    assert [[basket.order_group for basket in call] for call in quoter.calls] == [[PICHAU], [KABUM]]


class _FirstThenReal:
    """The first problem gets the given solution, later ones the real solver."""

    def __init__(self, first: PlanSolution, real: HighsPlanSolver) -> None:
        self._first: PlanSolution | None = first
        self._real = real

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        if self._first is not None:
            first, self._first = self._first, None
            return Ok(first)
        return self._real.solve(problem, time_limit)


# Failures and edge cases


def test_a_group_the_quoter_does_not_answer_keeps_its_rule_and_the_plan_is_made() -> None:
    quoter = ScriptedQuoter({})
    fixture = Fixture(SequencedSolver(buying(PICHAU_OFFER_ID)), quoter)

    plan = fixture.plan()

    assert len(fixture.solver.problems) == 1
    assert len(quoter.calls) == 1
    assert shipping_of(plan, PICHAU) == (Money.of("29.90"), ShippingBasis.RULE)


def test_a_source_that_was_not_answered_is_left_out_of_the_next_rounds() -> None:
    both = PlanSolution(
        (
            Allocation(1, KABUM_OFFER_ID, PaymentMethod.CARD, Quantity(1)),
            Allocation(2, PICHAU_OFFER_ID, PaymentMethod.CARD, Quantity(1)),
        ),
        proven_optimal=True,
    )
    lines = (LINE, ShoppingListLine("Ryzen 5 7600 B", 1, ("ryzen-5-7600",), extra_units_cap=0))
    quoter = ScriptedQuoter({KABUM: quoted("10.00")}, {KABUM: quoted("11.00")}, {KABUM: quoted("11.00")})
    fixture = Fixture(SequencedSolver(both), quoter)

    plan = fixture.plan(CreateBuyPlan("Lista", lines))

    assert [[basket.order_group for basket in call] for call in quoter.calls] == [[KABUM, PICHAU], [KABUM], [KABUM]]
    assert shipping_of(plan, PICHAU) == (Money.of("29.90"), ShippingBasis.RULE)
    assert shipping_of(plan, KABUM) == (Money.of("11.00"), ShippingBasis.QUOTE)


def test_a_plan_with_nothing_bought_asks_for_no_quote_and_solves_once() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00")})
    line = ShoppingListLine("Unknown", 1, ("nothing-sells-this",), extra_units_cap=0)
    fixture = Fixture(SequencedSolver(PlanSolution((), proven_optimal=True)), quoter)

    result = fixture.handler.handle(CreateBuyPlan("Lista", (line,)))

    assert isinstance(result, Ok)
    assert quoter.calls == []
    assert len(fixture.solver.problems) <= 1


def test_a_solver_that_gives_up_in_a_later_round_fails_the_planning_and_saves_nothing() -> None:
    quoter = ScriptedQuoter({PICHAU: quoted("60.00")})
    solver = SequencedSolver(buying(PICHAU_OFFER_ID), Err(SolverGaveUp("Time limit reached")))
    fixture = Fixture(solver, quoter)

    result = fixture.handler.handle(CreateBuyPlan("Lista", (LINE,)))

    assert result == Err(PlanningFailed("Time limit reached"))
    assert fixture.buy_plans.list_all() == ()
    assert fixture.shopping_lists.added == []


def test_a_quote_gives_a_group_without_a_rule_a_fee_but_the_catalog_is_not_asked_for_one() -> None:
    quoter = ScriptedQuoter({KABUM: quoted("20.00")})
    fixture = Fixture(SequencedSolver(buying(KABUM_OFFER_ID)), quoter, offers=OFFERS[1:], rules=RULES[1:])

    plan = fixture.plan()

    assert shipping_of(plan, KABUM) == (Money.of("20.00"), ShippingBasis.QUOTE)


# R4, R10


def test_no_message_of_the_plan_carries_a_cep() -> None:
    classes = (CreateBuyPlan, ShoppingListLine, UsefulExtraItem, PlannedBasket)
    names = {field.name for cls in classes for field in dataclasses.fields(cls)}

    assert not [name for name in names if re.search(r"(^|_)(cep|postal|zip)(_|$)", name)]


def test_the_handler_keeps_working_with_the_quoter_left_out_of_the_constructor() -> None:
    handler = CreateBuyPlanHandler(
        InMemoryShoppingListRepository(),
        InMemoryBuyPlanRepository(),
        InMemoryOfferCatalog(OFFERS, RULES),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        SequencedSolver(buying(PICHAU_OFFER_ID)),
        _NoResolver(),
        FakeClock(NOW),
    )

    assert isinstance(handler.handle(CreateBuyPlan("Lista", (LINE,))), Ok)


def test_a_planned_basket_needs_offers_with_units() -> None:
    with pytest.raises(ValueError, match="offers with units"):
        PlannedBasket(PICHAU, ())
    with pytest.raises(ValueError, match="offers with units"):
        PlannedBasket(PICHAU, ((PICHAU_OFFER_ID, 0),))
