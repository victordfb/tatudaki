import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan
from cava.core.planning.application.handlers.create_buy_plan_handler import CreateBuyPlanHandler
from cava.core.planning.application.handlers.replan_remaining_handler import ReplanRemainingHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.offer_refresher import REFRESH_AFTER, OfferRefresh
from cava.core.planning.application.ports.plan_alerts import PlanReport
from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Ok
from tests.unit.core.planning.application.test_create_buy_plan_handler import (
    FREE_SHIPPING,
    NOW,
    RYZEN_LINE,
    RYZEN_OFFERS,
    RYZEN_SPLIT_SOLVED,
    RecordingShoppingListRepository,
    StubPlanSolver,
    StubProductResolver,
)
from tests.unit.core.planning.application.test_replan_remaining_handler import OFFERS, SHIPPING, Fixture, SpySolver


@dataclass
class FakeRefresher:
    answer: OfferRefresh = field(default_factory=lambda: OfferRefresh(False))
    failure: Exception | None = None
    calls: list[tuple[frozenset[ProductId], timedelta, datetime]] = field(default_factory=list)

    def refresh(self, product_ids: frozenset[ProductId], older_than: timedelta, now: datetime) -> OfferRefresh:
        self.calls.append((product_ids, older_than, now))
        if self.failure is not None:
            raise self.failure
        return self.answer


@dataclass
class RecordingAlerts:
    reports: list[PlanReport] = field(default_factory=list)

    def report(self, report: PlanReport) -> None:
        self.reports.append(report)


def create_handler(refresher: FakeRefresher | None) -> tuple[CreateBuyPlanHandler, InMemoryBuyPlanRepository]:
    buy_plans = InMemoryBuyPlanRepository()
    handler = CreateBuyPlanHandler(
        RecordingShoppingListRepository(),
        buy_plans,
        InMemoryOfferCatalog(RYZEN_OFFERS, FREE_SHIPPING),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        StubPlanSolver(RYZEN_SPLIT_SOLVED),
        StubProductResolver(()),
        FakeClock(NOW),
        offer_refresher=refresher,
    )
    return handler, buy_plans


def the_plan(handler: CreateBuyPlanHandler, buy_plans: InMemoryBuyPlanRepository, mode: str):  # type: ignore[no-untyped-def]
    result = handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), mode=mode))  # type: ignore[arg-type]
    assert isinstance(result, Ok), result
    plan = buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert plan is not None
    return plan


def test_a_purchase_list_refreshes_the_products_of_its_lines_older_than_two_hours_before_the_solve() -> None:
    refresher = FakeRefresher(OfferRefresh(True, ()))
    handler, buy_plans = create_handler(refresher)

    plan = the_plan(handler, buy_plans, "purchase")

    [(products, older_than, now)] = refresher.calls
    assert timedelta(hours=2) == REFRESH_AFTER
    assert (older_than, now) == (REFRESH_AFTER, NOW)
    assert products == frozenset({ProductId("ryzen-5-7600")})
    assert plan.refresh_failed_sources == ()


def test_a_refresh_that_failed_for_some_sources_is_noted_on_the_plan_and_the_plan_is_still_made() -> None:
    handler, buy_plans = create_handler(FakeRefresher(OfferRefresh(True, ("Kabum", "Pichau"))))

    plan = the_plan(handler, buy_plans, "purchase")

    assert plan.refresh_failed_sources == ("Kabum", "Pichau")
    assert plan.source_orders


def test_nothing_attempted_stores_no_note() -> None:
    handler, buy_plans = create_handler(FakeRefresher(OfferRefresh(False)))

    assert the_plan(handler, buy_plans, "purchase").refresh_failed_sources is None


def test_a_quote_list_never_refreshes() -> None:
    refresher = FakeRefresher(OfferRefresh(True, ("Kabum",)))
    handler, buy_plans = create_handler(refresher)

    plan = the_plan(handler, buy_plans, "quote")

    assert refresher.calls == []
    assert plan.refresh_failed_sources is None


def test_without_a_refresher_there_is_no_note() -> None:
    handler, buy_plans = create_handler(None)

    assert the_plan(handler, buy_plans, "purchase").refresh_failed_sources is None


def test_an_exception_of_the_refresher_is_logged_with_its_traceback_and_the_plan_is_still_made(
    caplog: pytest.LogCaptureFixture,
) -> None:
    handler, buy_plans = create_handler(FakeRefresher(failure=RuntimeError("page said: secret-token")))

    with caplog.at_level(logging.ERROR):
        plan = the_plan(handler, buy_plans, "purchase")

    assert plan.refresh_failed_sources is None
    [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert isinstance(record.exc_info, tuple)
    assert record.exc_info[0] is RuntimeError
    assert plan.source_orders


def test_the_refresh_comes_before_the_offers_are_read() -> None:
    order: list[str] = []

    class Catalog(InMemoryOfferCatalog):
        def offers_for(self, product_ids, quotes=None):
            order.append("offers")
            return super().offers_for(product_ids, quotes)

    class Refresher(FakeRefresher):
        def refresh(self, product_ids, older_than, now):
            order.append("refresh")
            return super().refresh(product_ids, older_than, now)

    handler = CreateBuyPlanHandler(
        RecordingShoppingListRepository(),
        InMemoryBuyPlanRepository(),
        Catalog(RYZEN_OFFERS, FREE_SHIPPING),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        StubPlanSolver(RYZEN_SPLIT_SOLVED),
        StubProductResolver(()),
        FakeClock(NOW),
        offer_refresher=Refresher(),
    )

    assert isinstance(handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,))), Ok)
    assert order[0] == "refresh"
    assert "offers" in order


def a_remaining_fixture(refresher: FakeRefresher, alerts: RecordingAlerts | None = None) -> Fixture:
    fixture = Fixture()
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog(OFFERS, SHIPPING),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        SpySolver(),
        offer_refresher=refresher,
    )
    fixture.handler = ReplanRemainingHandler(
        fixture.shopping_lists, fixture.buy_plans, fixture.recorded, planner, fixture.clock, alerts
    )
    fixture.record(fixture.v2, 1)
    return fixture


def test_replanning_what_remains_refreshes_only_the_products_still_to_buy() -> None:
    refresher = FakeRefresher(OfferRefresh(True, ("Pichau",)))
    fixture = a_remaining_fixture(refresher)

    result = fixture.replan()

    assert isinstance(result, Ok)
    [(products, older_than, now)] = refresher.calls
    assert (older_than, now) == (REFRESH_AFTER, fixture.clock.now())
    assert products == frozenset({ProductId("ram"), ProductId("ssd")})
    assert fixture.latest().refresh_failed_sources == ("Pichau",)
    assert fixture.latest().version_reasons == ()


def test_replanning_what_remains_reports_the_conditions_of_the_saved_plan_as_a_check() -> None:
    alerts = RecordingAlerts()
    fixture = a_remaining_fixture(FakeRefresher(OfferRefresh(False)), alerts)

    assert isinstance(fixture.replan(), Ok)

    [report] = alerts.reports
    assert (report.event, report.version, report.is_complete, report.deadline_met) == ("checked", 2, True, None)
    assert report.shopping_list_id == fixture.list_id
    assert (report.previous_version, report.reasons) == (None, ())


def test_a_failing_alert_does_not_fail_the_replan_of_what_remains() -> None:
    class Failing:
        def report(self, report: PlanReport) -> None:
            raise RuntimeError("down")

    fixture = a_remaining_fixture(FakeRefresher(), None)
    fixture.handler = ReplanRemainingHandler(
        fixture.shopping_lists,
        fixture.buy_plans,
        fixture.recorded,
        ShoppingListPlanner(
            InMemoryOfferCatalog(OFFERS, SHIPPING), InMemoryCouponCatalog(), InMemoryCashbackCatalog(), SpySolver()
        ),
        fixture.clock,
        Failing(),
    )

    assert isinstance(fixture.replan(), Ok)
    assert len(fixture.buy_plans.list_for(fixture.shopping_list.shopping_list_id)) == 2


def test_a_planner_plan_without_refresh_never_calls_the_refresher() -> None:
    refresher = FakeRefresher(OfferRefresh(True, ("Kabum",)))
    planner = ShoppingListPlanner(
        InMemoryOfferCatalog(RYZEN_OFFERS, FREE_SHIPPING),
        InMemoryCouponCatalog(),
        InMemoryCashbackCatalog(),
        StubPlanSolver(RYZEN_SPLIT_SOLVED),
        offer_refresher=refresher,
    )
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Ryzen",
        PlanningMode.PURCHASE,
        [LineDraft("Ryzen", 3, ("ryzen-5-7600",), False, ())],
        NOW,
    )
    assert isinstance(created, Ok)

    planned = planner.plan(created.value, NOW, include_stale=False)

    assert isinstance(planned, Ok)
    assert refresher.calls == []
    assert planned.value.buy_plan.refresh_failed_sources is None
    assert planned.value.problem.offers
