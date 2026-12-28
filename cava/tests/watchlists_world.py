"""Helpers shared by the watchlist tests: instants, prices, plans and a fully faked evaluator."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID, uuid7

from cava.core.monitoring.application.queries.monitoring_run_view import ListResultView, MonitoringRunView
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import (
    ListOutcome,
    WatchlistAlertsEvaluated,
)
from cava.core.watchlists.application.handlers.watchlist_alert_evaluator import WatchlistAlertEvaluator
from cava.core.watchlists.application.ports.best_prices import BestPrice
from cava.core.watchlists.application.ports.coupon_sources import CouponUse
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord, SavedListRef
from cava.core.watchlists.domain.alert_thresholds import AlertThresholds
from cava.core.watchlists.domain.coupon_lowering import CouponKey
from cava.core.watchlists.domain.list_reference import ListReference, ReferenceKind
from cava.core.watchlists.domain.price_rules import HistoryPoint
from cava.core.watchlists.domain.watchlist_item import WatchlistItem
from cava.core.watchlists.infrastructure.in_memory import (
    FakeAlertGateway,
    FakeBestPrices,
    FakeCouponSources,
    FakePriceHistory,
    FakeProductNames,
    FakeSavedListPlans,
    InMemoryListReferenceRepository,
    InMemoryWatchlistRepository,
)
from tests.monitoring_world import sao_paulo

RUN = sao_paulo(28, 11)
RTX = UUID(int=5070)
RTX_NAME = "RTX 5070"
LIST_ID = UUID(int=3)
LIST_NAME = "3 PCs"


def money(text: str) -> Money:
    return Money.of(text)


def days_before(instant: datetime, days: int, hours: int = 0) -> datetime:
    return instant - timedelta(days=days, hours=hours)


def a_plan(total: str, created_at: datetime, *, complete: bool = True, plan_id: UUID | None = None) -> PlanRecord:
    return PlanRecord(plan_id or uuid7(), created_at, complete, money(total))


def a_point(price: str, seen_at: datetime) -> HistoryPoint:
    return HistoryPoint(seen_at, money(price))


def a_best_price(price: str, seen_at: datetime = RUN, source: str = "Kabum") -> BestPrice:
    return BestPrice(money(price), source, seen_at)


def coupon(source: str, code: str) -> CouponUse:
    key = CouponKey.of(source, code)
    return CouponUse(key, source, key.code)


@dataclass
class EvaluatorWorld:
    """The evaluator over the in-memory fakes; every collaborator is reachable to arrange and to assert."""

    clock: FakeClock = field(default_factory=lambda: FakeClock(RUN))
    items: InMemoryWatchlistRepository = field(default_factory=InMemoryWatchlistRepository)
    references: InMemoryListReferenceRepository = field(default_factory=InMemoryListReferenceRepository)
    plans: FakeSavedListPlans = field(default_factory=FakeSavedListPlans)
    coupons: FakeCouponSources = field(default_factory=FakeCouponSources)
    best: FakeBestPrices = field(default_factory=FakeBestPrices)
    history: FakePriceHistory = field(default_factory=FakePriceHistory)
    names: FakeProductNames = field(default_factory=lambda: FakeProductNames({RTX: RTX_NAME}))
    alerts: FakeAlertGateway = field(default_factory=FakeAlertGateway)
    thresholds: AlertThresholds | None = None

    def evaluator(self) -> WatchlistAlertEvaluator:
        arguments: list[object] = [
            self.items,
            self.references,
            self.plans,
            self.coupons,
            self.coupons,
            self.best,
            self.history,
            self.names,
            self.alerts,
            self.clock,
        ]
        if self.thresholds is not None:
            arguments.append(self.thresholds)
        return WatchlistAlertEvaluator(*arguments)  # type: ignore[arg-type]

    def evaluate(self, lists: Iterable[ListOutcome] = (), run_started_at: datetime = RUN) -> WatchlistAlertsEvaluated:
        return self.evaluator().evaluate(run_started_at, tuple(lists))

    def watch(self, product_id: UUID = RTX, target: str | None = None, added_at: datetime = RUN) -> None:
        item = WatchlistItem(product_id, None if target is None else money(target), added_at)
        assert self.items.add(item)

    def price(self, price: str, product_id: UUID = RTX, seen_at: datetime = RUN) -> None:
        self.best.prices[product_id] = a_best_price(price, seen_at)

    def no_price(self, product_id: UUID = RTX) -> None:
        self.best.prices.pop(product_id, None)

    def saved_list(self, *plans: PlanRecord, list_id: UUID = LIST_ID) -> None:
        self.plans.plans[list_id] = tuple(plans)
        self.plans.lists = (*self.plans.lists, SavedListRef(list_id, LIST_NAME))

    def reference(self, total: str, kind: ReferenceKind = ReferenceKind.ALERTED, list_id: UUID = LIST_ID) -> None:
        self.references.save(ListReference(list_id, money(total), kind, RUN, uuid7()))

    def outcome(self, plan: PlanRecord, list_id: UUID = LIST_ID, name: str = LIST_NAME) -> ListOutcome:
        return ListOutcome(list_id, name, plan.plan_id)


def a_run(status: str, *lists: ListResultView, started: bool = True) -> MonitoringRunView:
    return MonitoringRunView(
        run_id=uuid7(),
        status=status,
        trigger="scheduled",
        due_at=RUN,
        started_at=RUN if started else None,
        finished_at=RUN,
        skip_reason=None,
        failure_kind=None,
        failure_detail=None,
        sources=(),
        lists=lists,
    )


def a_list_result(outcome: str, list_id: UUID = LIST_ID, plan_id: UUID | None = None) -> ListResultView:
    return ListResultView(list_id, LIST_NAME, outcome, plan_id, Money.of("1.00"), True, None, None)
