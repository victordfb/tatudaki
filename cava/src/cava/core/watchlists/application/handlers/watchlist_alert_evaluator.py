import logging
from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.clock import Clock
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import (
    AlertAction,
    ListOutcome,
    WatchlistAlertsEvaluated,
)
from cava.core.watchlists.application.ports.alert_gateway import AlertGateway, PayloadValue
from cava.core.watchlists.application.ports.best_prices import BestPrice, BestPrices
from cava.core.watchlists.application.ports.coupon_sources import AppliedCoupons, VerifiedCoupons
from cava.core.watchlists.application.ports.list_reference_repository import ListReferenceRepository
from cava.core.watchlists.application.ports.price_history import PriceHistory
from cava.core.watchlists.application.ports.product_names import ProductNames
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord, SavedListPlans
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.domain.alert_kinds import (
    COUPON_LOWERS_LIST,
    LIST_CHEAPER,
    PRICE_90_DAY_LOW,
    PRICE_BELOW_TARGET,
)
from cava.core.watchlists.domain.alert_thresholds import DEFAULT_THRESHOLDS, HISTORY_END_MARGIN, AlertThresholds
from cava.core.watchlists.domain.alert_titles import (
    below_target_title,
    coupon_lowers_list_title,
    list_cheaper_title,
    ninety_day_low_title,
    rounded_percent,
)
from cava.core.watchlists.domain.coupon_lowering import CouponKey, coupons_lowering
from cava.core.watchlists.domain.list_cheaper import is_cheaper_enough, percent_cheaper
from cava.core.watchlists.domain.list_reference import ListReference, ReferenceKind
from cava.core.watchlists.domain.price_rules import (
    AlertDecision,
    HistoryPoint,
    below_target,
    history_span_days,
    low_alert_state,
    lowest_before,
)
from cava.core.watchlists.domain.watchlist_item import WatchlistItem

_logger = logging.getLogger(__name__)


class _Report:
    def __init__(self) -> None:
        self.raised: list[AlertAction] = []
        self.suppressed: list[AlertAction] = []
        self.cleared: list[AlertAction] = []
        self.skipped: list[str] = []

    def result(self) -> WatchlistAlertsEvaluated:
        return WatchlistAlertsEvaluated(
            tuple(self.raised), tuple(self.suppressed), tuple(self.cleared), tuple(self.skipped)
        )


class WatchlistAlertEvaluator:
    """Applies the rules of BR-MON-8, 9, 10 and 12 after a run; one list or item failing never stops the others."""

    def __init__(
        self,
        items: WatchlistRepository,
        references: ListReferenceRepository,
        plans: SavedListPlans,
        applied_coupons: AppliedCoupons,
        verified_coupons: VerifiedCoupons,
        best_prices: BestPrices,
        price_history: PriceHistory,
        product_names: ProductNames,
        alerts: AlertGateway,
        clock: Clock,
        thresholds: AlertThresholds = DEFAULT_THRESHOLDS,
    ) -> None:
        self._items = items
        self._references = references
        self._plans = plans
        self._applied_coupons = applied_coupons
        self._verified_coupons = verified_coupons
        self._best_prices = best_prices
        self._price_history = price_history
        self._product_names = product_names
        self._alerts = alerts
        self._clock = clock
        self._thresholds = thresholds

    def evaluate(self, run_started_at: datetime, lists: tuple[ListOutcome, ...]) -> WatchlistAlertsEvaluated:
        report = _Report()
        for outcome in lists:
            try:
                self._evaluate_list(outcome, report)
            except Exception:
                _logger.exception("Could not evaluate the alerts of the list %s", outcome.shopping_list_id)
                report.skipped.append(f"list {outcome.shopping_list_id}: failed")
        try:
            self._evaluate_items(run_started_at, report)
        except Exception:
            _logger.exception("Could not evaluate the alerts of the watchlist")
            report.skipped.append("watchlist: failed")
        return report.result()

    def _evaluate_list(self, outcome: ListOutcome, report: _Report) -> None:
        plans = self._plans.plans_of(outcome.shopping_list_id)
        new = next((plan for plan in plans if plan.plan_id == outcome.buy_plan_id), None)
        if new is None:
            _logger.warning("The plan %s of the list %s was not found", outcome.buy_plan_id, outcome.shopping_list_id)
            report.skipped.append(f"list {outcome.shopping_list_id}: plan not found")
            return
        if not new.is_complete:
            report.skipped.append(f"list {outcome.shopping_list_id}: incomplete plan")
            return
        complete = [plan for plan in plans if plan.is_complete]
        try:
            self._check_cheaper(outcome, new, complete[-1], report)
        except Exception:
            _logger.exception("Could not evaluate the alerts of the list %s", outcome.shopping_list_id)
            report.skipped.append(f"list {outcome.shopping_list_id}: failed")
        try:
            self._check_coupons(outcome, new, complete, report)
        except Exception:
            _logger.exception("Could not evaluate the alerts of the list %s", outcome.shopping_list_id)
            report.skipped.append(f"list {outcome.shopping_list_id}: failed")

    def _check_cheaper(self, outcome: ListOutcome, new: PlanRecord, oldest: PlanRecord, report: _Report) -> None:
        list_id = outcome.shopping_list_id
        reference = self._references.get(list_id)
        if reference is None:
            reference = ListReference(
                list_id, oldest.real_total, ReferenceKind.FIRST_PLAN, self._clock.now(), oldest.plan_id
            )
            self._references.save(reference)
        percent = percent_cheaper(reference.total, new.real_total)
        if percent is None or not is_cheaper_enough(
            reference.total, new.real_total, self._thresholds.list_cheaper_percent
        ):
            return
        subject = str(list_id)
        self._clear(LIST_CHEAPER, subject, report)
        payload: dict[str, PayloadValue] = {
            "list": subject,
            "name": outcome.name,
            "reference_total": str(reference.total.amount),
            "new_total": str(new.real_total.amount),
            "percent": str(rounded_percent(percent)),
        }
        self._raise(LIST_CHEAPER, subject, list_cheaper_title(outcome.name, percent), payload, report)
        self._references.save(
            ListReference(list_id, new.real_total, ReferenceKind.ALERTED, self._clock.now(), new.plan_id)
        )

    def _check_coupons(
        self, outcome: ListOutcome, new: PlanRecord, complete: list[PlanRecord], report: _Report
    ) -> None:
        applied = self._applied_coupons.of_plan(new.plan_id)
        applied_keys = {use.key for use in applied}
        previous = next((plan for plan in complete if plan.created_at < new.created_at), None)
        if previous is not None:
            verified = self._verified_coupons.verified_between(previous.created_at, new.created_at)
            lowering = coupons_lowering(
                previous.real_total, new.real_total, applied_keys, (use.key for use in verified)
            )
            names = {use.key: use.source_name for use in applied}
            for key in lowering:
                code = key.code
                payload: dict[str, PayloadValue] = {
                    "list": str(outcome.shopping_list_id),
                    "name": outcome.name,
                    "coupon": code,
                    "source": names[key],
                    "previous_total": str(previous.real_total.amount),
                    "new_total": str(new.real_total.amount),
                }
                title = coupon_lowers_list_title(code, names[key], outcome.name)
                self._raise(COUPON_LOWERS_LIST, _coupon_subject(outcome.shopping_list_id, key), title, payload, report)
        still_applied = {_coupon_subject(outcome.shopping_list_id, key) for key in applied_keys}
        prefix = f"{outcome.shopping_list_id}|"
        for subject in self._alerts.open_subjects(COUPON_LOWERS_LIST):
            if subject.startswith(prefix) and subject not in still_applied:
                self._clear(COUPON_LOWERS_LIST, subject, report)

    def _evaluate_items(self, run_started_at: datetime, report: _Report) -> None:
        items = self._items.list_all()
        if not items:
            return
        product_ids = frozenset(item.product_id for item in items)
        now = self._clock.now()
        best = self._best_prices.best_for(product_ids, now)
        history = self._price_history.points(
            product_ids, run_started_at - self._thresholds.low_window, now + HISTORY_END_MARGIN
        )
        names = self._product_names.names_of(product_ids)
        open_lows = set(self._alerts.open_subjects(PRICE_90_DAY_LOW))
        for item in items:
            try:
                self._evaluate_item(item, best, history, names, open_lows, run_started_at, report)
            except Exception:
                _logger.exception("Could not evaluate the alerts of the product %s", item.product_id)
                report.skipped.append(f"product {item.product_id}: failed")

    def _evaluate_item(
        self,
        item: WatchlistItem,
        best: Mapping[UUID, BestPrice],
        history: Mapping[UUID, tuple[HistoryPoint, ...]],
        names: Mapping[UUID, str],
        open_lows: set[str],
        run_started_at: datetime,
        report: _Report,
    ) -> None:
        product_id = item.product_id
        subject = str(product_id)
        name = names.get(product_id)
        if name is None:
            _logger.warning("The product %s is on the watchlist but unknown; it is not evaluated", product_id)
            report.skipped.append(f"product {product_id}: unknown product")
            return
        offer = best.get(product_id)
        if offer is None:
            report.skipped.append(f"product {product_id}: no fresh price")
            return
        if below_target(offer.price, item.target_price):
            payload: dict[str, PayloadValue] = {
                "product": subject,
                "name": name,
                "price": str(offer.price.amount),
                "target": None if item.target_price is None else str(item.target_price.amount),
                "source": offer.source,
            }
            self._raise(PRICE_BELOW_TARGET, subject, below_target_title(name, offer.price), payload, report)
        else:
            self._clear(PRICE_BELOW_TARGET, subject, report)
        points = history.get(product_id, ())
        decision = low_alert_state(offer.price, points, run_started_at, self._thresholds, subject in open_lows)
        if decision is AlertDecision.RAISE:
            previous_low = lowest_before(points, run_started_at, self._thresholds)
            low_payload: dict[str, PayloadValue] = {
                "product": subject,
                "name": name,
                "price": str(offer.price.amount),
                "previous_low": None if previous_low is None else str(previous_low.amount),
                "history_days": history_span_days(points, run_started_at, self._thresholds),
            }
            self._raise(PRICE_90_DAY_LOW, subject, ninety_day_low_title(name, offer.price), low_payload, report)
        elif decision is AlertDecision.CLEAR:
            self._clear(PRICE_90_DAY_LOW, subject, report)

    def _raise(
        self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue], report: _Report
    ) -> None:
        outcome = self._alerts.raise_alert(alert_type, subject, title, payload)
        (report.raised if outcome == "raised" else report.suppressed).append(AlertAction(alert_type, subject))

    def _clear(self, alert_type: str, subject: str, report: _Report) -> None:
        if self._alerts.clear_alert(alert_type, subject):
            report.cleared.append(AlertAction(alert_type, subject))


def _coupon_subject(list_id: UUID, key: CouponKey) -> str:
    return f"{list_id}|{key.source}|{key.code}"
