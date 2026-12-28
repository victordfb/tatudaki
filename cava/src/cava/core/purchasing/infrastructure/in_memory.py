import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime

from cava.core.purchasing.application.ports.planned_plans import PlannedList, PlannedPlan
from cava.core.purchasing.application.ports.shipping_actuals import RecordedShipping
from cava.core.purchasing.domain.coupon_use import CouponUseOutcome
from cava.core.purchasing.domain.purchase import Purchase, PurchaseId
from cava.core.purchasing.domain.purchase_list import PurchaseList, PurchaseListStatus


class InMemoryPurchaseListRepository:
    def __init__(self) -> None:
        self._lists: dict[uuid.UUID, PurchaseList] = {}

    def add(self, purchase_list: PurchaseList) -> None:
        if purchase_list.shopping_list_id in self._lists:
            raise ValueError(f"purchase list {purchase_list.shopping_list_id} was already added")
        self._lists[purchase_list.shopping_list_id] = purchase_list

    def get(self, shopping_list_id: uuid.UUID) -> PurchaseList | None:
        return self._lists.get(shopping_list_id)

    def save(self, purchase_list: PurchaseList) -> None:
        if purchase_list.shopping_list_id not in self._lists:
            raise ValueError(f"purchase list {purchase_list.shopping_list_id} was never added")
        self._lists[purchase_list.shopping_list_id] = purchase_list

    def list_open(self) -> tuple[PurchaseList, ...]:
        return tuple(item for item in self.list_all() if item.status is PurchaseListStatus.TO_BUY)

    def list_all(self) -> tuple[PurchaseList, ...]:
        return tuple(sorted(self._lists.values(), key=lambda item: (item.marked_at, item.shopping_list_id)))


class InMemoryPurchaseRepository:
    """Purchases held in memory, for tests; also the `ShippingActuals` of the estimate table."""

    def __init__(self, purchase_lists: InMemoryPurchaseListRepository) -> None:
        self._purchase_lists = purchase_lists
        self._purchases: dict[PurchaseId, Purchase] = {}

    def add_with_freeze(self, purchase: Purchase, frozen_list: PurchaseList) -> None:
        if self.for_plan_order(purchase.plan_id, purchase.order_number) is not None:
            raise ValueError(f"order {purchase.order_number} of plan {purchase.plan_id} was already recorded")
        current = self._purchase_lists.get(frozen_list.shopping_list_id)
        if current is None:
            raise ValueError(f"purchase list {frozen_list.shopping_list_id} was never added")
        self._purchases[purchase.purchase_id] = purchase
        if current.frozen_at is None:
            self._purchase_lists.save(replace(current, frozen_at=frozen_list.frozen_at))

    def get(self, purchase_id: PurchaseId) -> Purchase | None:
        return self._purchases.get(purchase_id)

    def for_list(self, shopping_list_id: uuid.UUID) -> tuple[Purchase, ...]:
        return self._ordered(p for p in self._purchases.values() if p.shopping_list_id == shopping_list_id)

    def for_plan_order(self, plan_id: uuid.UUID, order_number: int) -> Purchase | None:
        return next(
            (p for p in self._purchases.values() if (p.plan_id, p.order_number) == (plan_id, order_number)), None
        )

    def placed_between(self, since: datetime, until: datetime) -> tuple[Purchase, ...]:
        return self._ordered(p for p in self._purchases.values() if since <= p.placed_at <= until)

    def set_arrival(self, purchase_id: PurchaseId, arrived_on: date, business_days: int, by: str, at: datetime) -> None:
        purchase = self._purchases.get(purchase_id)
        if purchase is None:
            raise ValueError(f"purchase {purchase_id.value} was never recorded")
        if purchase.is_arrived:
            raise ValueError(f"purchase {purchase_id.value} already arrived")
        self._purchases[purchase_id] = purchase.with_arrival(arrived_on, business_days, by, at)

    def recent(self, source: str, limit: int) -> tuple[RecordedShipping, ...]:
        own = sorted(
            (p for p in self._purchases.values() if p.source == source),
            key=lambda p: (p.placed_at, p.purchase_id),
            reverse=True,
        )
        return tuple(RecordedShipping(p.shipping_paid, p.arrival_business_days) for p in own[:limit])

    @staticmethod
    def _ordered(purchases: Iterable[Purchase]) -> tuple[Purchase, ...]:
        return tuple(sorted(purchases, key=lambda p: (p.recorded_at, p.purchase_id)))


@dataclass(frozen=True, slots=True)
class InMemoryPlannedPlans:
    """Plans and lists given by hand, for tests; `PlanningPlannedPlans` reads the real ones."""

    plans: tuple[PlannedPlan, ...] = ()
    lists: tuple[PlannedList, ...] = ()

    def find(self, plan_id: uuid.UUID) -> PlannedPlan | None:
        return next((plan for plan in self.plans if plan.plan_id == plan_id), None)

    def plans_of(self, shopping_list_id: uuid.UUID) -> tuple[PlannedPlan, ...]:
        own = sorted(
            (plan for plan in self.plans if plan.shopping_list_id == shopping_list_id), key=lambda p: p.version
        )
        return tuple(own)

    def list_info(self, shopping_list_id: uuid.UUID) -> PlannedList | None:
        return next((item for item in self.lists if item.shopping_list_id == shopping_list_id), None)


class FakeCouponUseVerifier:
    """Answers each code with what the test set, and remembers every call."""

    def __init__(self, outcomes: Mapping[str, CouponUseOutcome] | None = None) -> None:
        self._outcomes = dict(outcomes or {})
        self.calls: list[tuple[str, str | None, str, datetime, str, str]] = []

    def verify(
        self, source: str, seller: str | None, code: str, used_at: datetime, by: str, note: str
    ) -> CouponUseOutcome:
        self.calls.append((source, seller, code, used_at, by, note))
        return self._outcomes.get(code, CouponUseOutcome.VERIFIED)


class InMemoryOfferLimits:
    def __init__(self, limits: Mapping[str, int] | None = None) -> None:
        self._limits = dict(limits or {})

    def per_customer_limits(self, offer_ids: Collection[str]) -> dict[str, int]:
        return {offer_id: self._limits[offer_id] for offer_id in offer_ids if offer_id in self._limits}
