from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.alert_thresholds import AlertThresholds


class AlertDecision(StrEnum):
    RAISE = "raise"
    KEEP = "keep"
    CLEAR = "clear"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class HistoryPoint:
    seen_at: datetime
    price: Money


def below_target(price: Money, target: Money | None) -> bool:
    """Strictly below; an item without a target is never below it."""
    return target is not None and price < target


def history_span_days(history: Sequence[HistoryPoint], run_start: datetime, thresholds: AlertThresholds) -> int:
    """Whole days from the oldest price in the window to the run start; the run's own prices are not history."""
    before = _window_before(history, run_start, thresholds)
    if not before:
        return 0
    return (run_start - min(point.seen_at for point in before)).days


def lowest_before(history: Sequence[HistoryPoint], run_start: datetime, thresholds: AlertThresholds) -> Money | None:
    before = _window_before(history, run_start, thresholds)
    return min((point.price for point in before), default=None)


def low_alert_state(
    price: Money | None,
    history: Sequence[HistoryPoint],
    run_start: datetime,
    thresholds: AlertThresholds,
    is_open: bool,
) -> AlertDecision:
    """The 90-day-low alert (BR-MON-9). `history` holds the prices of the window up to now, the run's own included.

    No fresh price decides nothing. A new low needs the minimum history. An open alert stays while the price is at
    or below the lowest price on record in the window, and is cleared when a fresh price is above it.
    """
    if price is None:
        return AlertDecision.NONE
    window = [point for point in history if point.seen_at >= run_start - thresholds.low_window]
    if is_open:
        lowest = min((point.price for point in window), default=price)
        return AlertDecision.KEEP if price <= lowest else AlertDecision.CLEAR
    previous_low = lowest_before(window, run_start, thresholds)
    if previous_low is None or price >= previous_low:
        return AlertDecision.NONE
    oldest = min(point.seen_at for point in _window_before(window, run_start, thresholds))
    return AlertDecision.RAISE if run_start - oldest >= thresholds.low_min_history else AlertDecision.NONE


def _window_before(
    history: Sequence[HistoryPoint], run_start: datetime, thresholds: AlertThresholds
) -> list[HistoryPoint]:
    since = run_start - thresholds.low_window
    return [point for point in history if since <= point.seen_at < run_start]
