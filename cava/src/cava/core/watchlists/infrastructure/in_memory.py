from collections.abc import Iterable, Mapping
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.application.ports.alert_gateway import PayloadValue
from cava.core.watchlists.application.ports.best_prices import BestPrice
from cava.core.watchlists.application.ports.coupon_sources import CouponUse
from cava.core.watchlists.application.ports.product_resolver import ResolvedProduct, UnresolvableProduct
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord, SavedListRef
from cava.core.watchlists.domain.list_reference import ListReference
from cava.core.watchlists.domain.price_rules import HistoryPoint
from cava.core.watchlists.domain.watchlist_item import WatchlistItem


class InMemoryWatchlistRepository:
    def __init__(self) -> None:
        self._items: dict[UUID, WatchlistItem] = {}

    def add(self, item: WatchlistItem) -> bool:
        if item.product_id in self._items:
            return False
        self._items[item.product_id] = item
        return True

    def get(self, product_id: UUID) -> WatchlistItem | None:
        return self._items.get(product_id)

    def set_target(self, product_id: UUID, target_price: Money | None) -> bool:
        item = self._items.get(product_id)
        if item is None:
            return False
        self._items[product_id] = item.with_target(target_price)
        return True

    def remove(self, product_id: UUID) -> bool:
        return self._items.pop(product_id, None) is not None

    def list_all(self) -> tuple[WatchlistItem, ...]:
        return tuple(sorted(self._items.values(), key=lambda item: (item.added_at, item.product_id)))


class InMemoryListReferenceRepository:
    def __init__(self) -> None:
        self._references: dict[UUID, ListReference] = {}

    def get(self, shopping_list_id: UUID) -> ListReference | None:
        return self._references.get(shopping_list_id)

    def save(self, reference: ListReference) -> None:
        self._references[reference.shopping_list_id] = reference

    def list_all(self) -> tuple[ListReference, ...]:
        return tuple(self._references[key] for key in sorted(self._references))


class FakeProductResolver:
    """Answers per EAN from a script; an unscripted EAN is a new product."""

    def __init__(self, answers: Mapping[str, ResolvedProduct | UnresolvableProduct] | None = None) -> None:
        self._answers = dict(answers or {})
        self.calls: list[tuple[str | None, str | None, str | None, str | None]] = []

    def resolve(
        self, ean: str | None, mpn: str | None, brand: str | None, model: str | None
    ) -> ResolvedProduct | UnresolvableProduct:
        self.calls.append((ean, mpn, brand, model))
        answer = self._answers.get(ean or "")
        if answer is None:
            answer = ResolvedProduct(UUID(int=len(self._answers) + 1), created=True)
            self._answers[ean or ""] = answer
        return answer


class FakeSavedListPlans:
    def __init__(self, plans: Mapping[UUID, Iterable[PlanRecord]] | None = None) -> None:
        self.plans = {key: tuple(value) for key, value in (plans or {}).items()}
        self.lists: tuple[SavedListRef, ...] = ()

    def plans_of(self, shopping_list_id: UUID) -> tuple[PlanRecord, ...]:
        return tuple(sorted(self.plans.get(shopping_list_id, ()), key=lambda plan: plan.created_at, reverse=True))

    def saved_lists(self) -> tuple[SavedListRef, ...]:
        return self.lists


class FakeCouponSources:
    """Both coupon ports: what each plan applies, and the verification events with their instants."""

    def __init__(self) -> None:
        self.applied: dict[UUID, tuple[CouponUse, ...]] = {}
        self.verified: list[tuple[datetime, CouponUse]] = []

    def of_plan(self, plan_id: UUID) -> tuple[CouponUse, ...]:
        return self.applied.get(plan_id, ())

    def verified_between(self, after: datetime, until: datetime) -> tuple[CouponUse, ...]:
        return tuple(use for at, use in self.verified if after < at <= until)


class FakeBestPrices:
    def __init__(self, prices: Mapping[UUID, BestPrice] | None = None) -> None:
        self.prices = dict(prices or {})

    def best_for(self, product_ids: frozenset[UUID], at: datetime) -> Mapping[UUID, BestPrice]:
        return {key: price for key, price in self.prices.items() if key in product_ids}


class FakePriceHistory:
    def __init__(self, points: Mapping[UUID, Iterable[HistoryPoint]] | None = None) -> None:
        self.history = {key: tuple(value) for key, value in (points or {}).items()}

    def points(
        self, product_ids: frozenset[UUID], since: datetime, before: datetime
    ) -> Mapping[UUID, tuple[HistoryPoint, ...]]:
        return {
            key: tuple(sorted((p for p in points if since <= p.seen_at < before), key=lambda p: p.seen_at))
            for key, points in self.history.items()
            if key in product_ids
        }


class FakeProductNames:
    def __init__(self, names: Mapping[UUID, str] | None = None) -> None:
        self.names = dict(names or {})

    def names_of(self, product_ids: frozenset[UUID]) -> Mapping[UUID, str]:
        return {key: name for key, name in self.names.items() if key in product_ids}


class FakeAlertGateway:
    """Keeps one open alert per (type, subject), like the real alerts; `raise_alert` and `clear_alert` can fail."""

    def __init__(self) -> None:
        self.open: dict[tuple[str, str], tuple[str, Mapping[str, PayloadValue]]] = {}
        self.raised: list[tuple[str, str, str, Mapping[str, PayloadValue]]] = []
        self.failing: set[tuple[str, str]] = set()

    def raise_alert(self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue]) -> str:
        if (alert_type, subject) in self.failing:
            raise RuntimeError(f"cannot raise {alert_type} {subject}")
        if (alert_type, subject) in self.open:
            return "suppressed"
        self.open[(alert_type, subject)] = (title, payload)
        self.raised.append((alert_type, subject, title, payload))
        return "raised"

    def clear_alert(self, alert_type: str, subject: str) -> bool:
        return self.open.pop((alert_type, subject), None) is not None

    def open_subjects(self, alert_type: str) -> tuple[str, ...]:
        return tuple(sorted(subject for kind, subject in self.open if kind == alert_type))
