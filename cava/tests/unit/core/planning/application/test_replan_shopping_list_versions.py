import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Literal

import pytest

from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees
from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
)
from cava.core.planning.application.handlers.replan_shopping_list_handler import ReplanShoppingListHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.plan_alerts import PlanReport
from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.application.ports.recorded_purchases import PurchaseListState, PurchaseTracking
from cava.core.planning.domain.buy_plan import BuyPlan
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

NOW = datetime(2026, 12, 28, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
TO_BUY = PurchaseTracking(PurchaseListState.TO_BUY, False)


def an_offer(offer_id: str, price: str, *, stock: int | None = None) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId("ryzen"),
        order_group=KABUM,
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of(price)}),
        stock=stock,
        per_customer_limit=None,
        seen_at=NOW,
        expected_arrival=None,
    )


class CheapestSolver:
    def __init__(self, proven_optimal: bool = True) -> None:
        self.proven_optimal = proven_optimal
        self.outcome: Result[PlanSolution, SolverGaveUp] | None = None

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        if self.outcome is not None:
            return self.outcome
        offer = min(problem.offers, key=lambda candidate: candidate.unit_prices[PaymentMethod.CARD])
        allocation = Allocation(1, offer.offer_id, PaymentMethod.CARD, Quantity(1))
        return Ok(PlanSolution((allocation,), proven_optimal=self.proven_optimal))


@dataclass
class Tracked:
    tracking: PurchaseTracking = TO_BUY

    def tracking_of(self, shopping_list_id: ShoppingListId) -> PurchaseTracking:
        return self.tracking


@dataclass
class RecordingAlerts:
    reports: list[PlanReport] = field(default_factory=list)
    failure: Exception | None = None

    def report(self, report: PlanReport) -> None:
        self.reports.append(report)
        if self.failure is not None:
            raise self.failure


class Stage:
    """One list over in-memory repositories; `offers_are(...)` is what the next monitoring run found."""

    def __init__(self, tracking: PurchaseTracking | None = TO_BUY, alerts: RecordingAlerts | None = None) -> None:
        self.shopping_lists = InMemoryShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.clock = FakeClock(NOW)
        self.solver = CheapestSolver()
        self.alerts = alerts if alerts is not None else RecordingAlerts()
        self.tracked = None if tracking is None else Tracked(tracking)
        created = ShoppingList.create(
            ShoppingListId.new(),
            "Upgrade",
            PlanningMode.PURCHASE,
            [LineDraft("Ryzen", 1, ("ryzen",), False, ("ref",))],
            NOW - timedelta(days=1),
        )
        assert isinstance(created, Ok)
        self.shopping_list = created.value
        self.shopping_lists.add(self.shopping_list)
        self.shipping: tuple[ShippingRule, ...] = (ShippingRule(KABUM, Money.zero()),)

    def offers_are(self, *offers: Offer) -> None:
        planner = ShoppingListPlanner(
            InMemoryOfferCatalog(offers, self.shipping), InMemoryCouponCatalog(), InMemoryCashbackCatalog(), self.solver
        )
        self.handler = ReplanShoppingListHandler(
            self.shopping_lists, self.buy_plans, planner, self.clock, self.tracked, self.alerts
        )

    def replan(self) -> Result[ShoppingListReplanned, object]:
        self.clock.advance(timedelta(hours=1))
        return self.handler.handle(ReplanShoppingList(self.shopping_list.shopping_list_id.value))

    def replanned(self) -> ShoppingListReplanned:
        result = self.replan()
        assert isinstance(result, Ok), result
        return result.value

    def plans(self) -> tuple[BuyPlan, ...]:
        return self.buy_plans.list_for(self.shopping_list.shopping_list_id)


def marked_with_current_plan(price: str = "1000.00", offer_id: str = "kabum-ryzen") -> Stage:
    stage = Stage(tracking=None)
    stage.offers_are(an_offer(offer_id, price))
    stage.replanned()
    stage.tracked = Tracked(TO_BUY)
    stage.alerts.reports.clear()
    return stage


def test_a_material_change_of_a_marked_list_is_kept_as_the_next_version_with_its_reasons() -> None:
    stage = marked_with_current_plan("1000.00")
    [v1] = stage.plans()
    stage.offers_are(an_offer("kabum-ryzen", "900.00"))

    replanned = stage.replanned()

    v1_after, v2 = stage.plans()
    assert v1_after == v1
    assert v2.version_reasons == ("total_changed",)
    assert (replanned.new_version, replanned.version, replanned.reasons) == (True, 2, ("total_changed",))
    assert replanned.buy_plan_id == v2.buy_plan_id.value
    assert replanned.real_total == Money.of("900.00")


def test_the_new_version_is_reported_with_the_previous_one_and_both_totals() -> None:
    stage = marked_with_current_plan("1000.00")
    stage.offers_are(an_offer("kabum-ryzen", "900.00"))

    stage.replanned()

    [report] = stage.alerts.reports
    assert report == PlanReport(
        shopping_list_id=stage.shopping_list.shopping_list_id.value,
        shopping_list_name="Upgrade",
        version=2,
        deadline_met=None,
        is_complete=True,
        event="new_version",
        previous_version=1,
        previous_real_total=Money.of("1000.00"),
        real_total=Money.of("900.00"),
        reasons=("total_changed",),
    )


def test_an_immaterial_change_saves_nothing_and_points_at_the_current_plan() -> None:
    stage = marked_with_current_plan("9800.00")
    [v1] = stage.plans()
    stage.offers_are(an_offer("kabum-ryzen", "9790.00"))

    replanned = stage.replanned()

    assert stage.plans() == (v1,)
    assert replanned.new_version is False
    assert (replanned.buy_plan_id, replanned.version, replanned.reasons) == (v1.buy_plan_id.value, 1, ())
    assert (replanned.pay_now, replanned.real_total) == (Money.of("9800.00"), Money.of("9800.00"))
    assert replanned.shopping_list_id == stage.shopping_list.shopping_list_id.value


def test_an_immaterial_change_only_reports_the_conditions_of_the_current_plan() -> None:
    stage = marked_with_current_plan("9800.00")
    stage.offers_are(an_offer("kabum-ryzen", "9790.00"))

    stage.replanned()

    [report] = stage.alerts.reports
    assert (report.event, report.version, report.is_complete, report.deadline_met) == ("checked", 1, True, None)
    assert (report.previous_version, report.previous_real_total, report.reasons) == (None, None, ())


def test_a_chosen_offer_that_is_gone_makes_a_new_version_even_when_the_total_rises_a_little() -> None:
    stage = marked_with_current_plan("1000.00", offer_id="kabum-ryzen")
    stage.offers_are(an_offer("pichau-ryzen", "1005.00"))

    replanned = stage.replanned()

    assert (replanned.new_version, replanned.version, replanned.reasons) == (True, 2, ("offer_invalidated",))
    assert replanned.real_total == Money.of("1005.00")
    assert len(stage.plans()) == 2


def test_an_offer_whose_stock_fell_below_the_planned_units_makes_a_new_version() -> None:
    stage = marked_with_current_plan("1000.00")
    stage.offers_are(an_offer("kabum-ryzen", "1000.00", stock=0), an_offer("pichau-ryzen", "1005.00"))

    replanned = stage.replanned()

    assert replanned.reasons == ("offer_invalidated",)


def test_versions_are_sequential_and_a_dropped_candidate_uses_no_number() -> None:
    stage = marked_with_current_plan("1000.00")
    stage.offers_are(an_offer("kabum-ryzen", "1001.00"))
    dropped = stage.replanned()
    stage.offers_are(an_offer("kabum-ryzen", "800.00"))
    second = stage.replanned()
    stage.offers_are(an_offer("kabum-ryzen", "799.00"))
    dropped_again = stage.replanned()
    stage.offers_are(an_offer("kabum-ryzen", "700.00"))
    third = stage.replanned()

    assert [outcome.new_version for outcome in (dropped, second, dropped_again, third)] == [False, True, False, True]
    assert [outcome.version for outcome in (dropped, second, dropped_again, third)] == [1, 2, 2, 3]
    assert [plan.real_total for plan in stage.plans()] == [Money.of(price) for price in ("1000.00", "800.00", "700.00")]


def test_a_candidate_is_compared_with_the_current_plan_not_with_the_one_before() -> None:
    stage = marked_with_current_plan("1000.00")
    stage.offers_are(an_offer("kabum-ryzen", "960.00"))
    first = stage.replanned()
    stage.offers_are(an_offer("kabum-ryzen", "955.00"))
    second = stage.replanned()

    assert (first.new_version, second.new_version) == (True, False)
    assert second.buy_plan_id == first.buy_plan_id


def test_the_dropped_candidate_keeps_the_proof_of_the_current_plan_or_its_own_when_there_is_none() -> None:
    stage = marked_with_current_plan("1000.00")
    stage.solver.proven_optimal = False
    stage.offers_are(an_offer("kabum-ryzen", "1001.00"))

    kept = stage.replanned()

    assert kept.proven_optimal is True
    [current] = stage.plans()
    legacy = Stage(tracking=TO_BUY)
    legacy.offers_are(an_offer("kabum-ryzen", "1000.00"))
    legacy.buy_plans.add(replace(current, shopping_list_id=legacy.shopping_list.shopping_list_id, proven_optimal=None))
    legacy.solver.proven_optimal = False
    assert legacy.replanned().proven_optimal is False


def test_a_marked_list_without_any_plan_saves_the_candidate_as_version_one_without_reasons() -> None:
    stage = Stage(tracking=TO_BUY)
    stage.offers_are(an_offer("kabum-ryzen", "1000.00"))

    replanned = stage.replanned()

    [plan] = stage.plans()
    assert (replanned.new_version, replanned.version, replanned.reasons) == (True, 1, ())
    assert plan.version_reasons == ()
    assert replanned.buy_plan_id == plan.buy_plan_id.value


@pytest.mark.parametrize("tracking", [None, PurchaseTracking(), PurchaseTracking(PurchaseListState.NOT_MARKED, False)])
def test_an_unmarked_list_gets_a_plan_per_run_even_when_nothing_changed_and_raises_nothing(
    tracking: PurchaseTracking | None,
) -> None:
    stage = Stage(tracking=tracking)
    stage.offers_are(an_offer("kabum-ryzen", "1000.00"))

    first, second = stage.replanned(), stage.replanned()

    assert len(stage.plans()) == 2
    assert (first.new_version, second.new_version, second.version) == (True, True, 2)
    assert all(plan.version_reasons == () for plan in stage.plans())
    assert stage.alerts.reports == []


def test_a_frozen_or_dismissed_list_is_refused_without_a_plan_or_an_alert() -> None:
    cases: tuple[tuple[PurchaseListState, bool, Literal["frozen", "dismissed"]], ...] = (
        (PurchaseListState.TO_BUY, True, "frozen"),
        (PurchaseListState.DISMISSED, False, "dismissed"),
    )
    for state, frozen, name in cases:
        stage = Stage(tracking=PurchaseTracking(state, frozen))
        stage.offers_are(an_offer("kabum-ryzen", "1000.00"))

        result = stage.replan()

        list_id = stage.shopping_list.shopping_list_id.value
        assert result == Err(ShoppingListNotReplannable(list_id, name))
        assert stage.plans() == ()
        assert stage.alerts.reports == []


def test_a_planning_failure_keeps_the_current_plan_and_reports_nothing() -> None:
    stage = marked_with_current_plan("1000.00")
    [v1] = stage.plans()
    stage.shipping = ()
    stage.offers_are(an_offer("kabum-ryzen", "500.00"))

    result = stage.replan()

    assert isinstance(result, Err)
    assert isinstance(result.error, MissingShippingFees)
    assert stage.plans() == (v1,)
    assert stage.alerts.reports == []


def test_a_failing_alert_never_fails_the_replan_and_the_new_version_stays_saved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stage = Stage(tracking=None, alerts=RecordingAlerts(failure=RuntimeError("channel down")))
    stage.offers_are(an_offer("kabum-ryzen", "1000.00"))
    stage.replanned()
    stage.tracked = Tracked(TO_BUY)
    stage.offers_are(an_offer("kabum-ryzen", "800.00"))

    with caplog.at_level(logging.ERROR):
        replanned = stage.replanned()

    assert (replanned.new_version, replanned.version) == (True, 2)
    assert len(stage.plans()) == 2
    [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert isinstance(record.exc_info, tuple)
    assert record.exc_info[0] is RuntimeError


def test_a_failing_alert_never_fails_a_dropped_candidate_either(caplog: pytest.LogCaptureFixture) -> None:
    stage = marked_with_current_plan("1000.00")
    stage.alerts.failure = RuntimeError("channel down")
    stage.offers_are(an_offer("kabum-ryzen", "1001.00"))

    with caplog.at_level(logging.ERROR):
        replanned = stage.replanned()

    assert replanned.new_version is False
    assert any(record.exc_info is not None for record in caplog.records)


def test_a_handler_without_alerts_behaves_the_same() -> None:
    stage = marked_with_current_plan("1000.00")
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog((an_offer("kabum-ryzen", "800.00"),), stage.shipping),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        stage.solver,
    )
    stage.handler = ReplanShoppingListHandler(
        stage.shopping_lists, stage.buy_plans, planner, stage.clock, stage.tracked
    )

    assert stage.replanned().version == 2


def test_a_replan_after_a_run_never_refreshes_the_offers() -> None:
    stage = marked_with_current_plan("1000.00")
    refreshed: list[object] = []

    class Spy:
        def refresh(self, *args: object) -> object:
            refreshed.append(args)
            raise AssertionError("a monitoring re-plan never refreshes")

    planner = ShoppingListPlanner(
        InMemoryOfferCatalog((an_offer("kabum-ryzen", "800.00"),), stage.shipping),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        stage.solver,
        offer_refresher=Spy(),  # type: ignore[arg-type]
    )
    stage.handler = ReplanShoppingListHandler(
        stage.shopping_lists, stage.buy_plans, planner, stage.clock, stage.tracked
    )

    assert stage.replanned().new_version is True
    assert refreshed == []


def test_the_replanned_result_defaults_describe_a_plain_saved_plan() -> None:
    replanned = ShoppingListReplanned(
        buy_plan_id=uuid.uuid7(),
        shopping_list_id=uuid.uuid7(),
        pay_now=Money.zero(),
        cashback=Money.zero(),
        real_total=Money.zero(),
        deadline_met=None,
        is_complete=True,
        proven_optimal=True,
    )

    assert (replanned.new_version, replanned.version, replanned.reasons) == (True, 1, ())


def test_the_current_plan_is_never_written_to_when_a_version_is_added() -> None:
    stage = marked_with_current_plan("1000.00")
    [before] = stage.plans()
    stage.offers_are(an_offer("kabum-ryzen", "500.00"))

    stage.replanned()

    assert stage.plans()[0] is before or stage.plans()[0] == before
    assert stage.plans()[0].version_reasons == ()
