from dataclasses import dataclass
from datetime import datetime
from typing import Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class ListOutcome:
    """A saved list the run re-optimized, with the plan it made."""

    shopping_list_id: UUID
    name: str
    buy_plan_id: UUID


@dataclass(frozen=True, slots=True)
class AlertAction:
    alert_type: str
    subject: str


@dataclass(frozen=True, slots=True)
class WatchlistAlertsEvaluated:
    raised: tuple[AlertAction, ...]
    suppressed: tuple[AlertAction, ...]
    cleared: tuple[AlertAction, ...]
    skipped: tuple[str, ...]  # why something was left out, one text each


@dataclass(frozen=True, slots=True)
class EvaluateWatchlistAlerts(Command[WatchlistAlertsEvaluated, Never]):
    """Raises and clears the watchlist alerts after a run that collected, identified and replanned."""

    run_started_at: datetime
    lists: tuple[ListOutcome, ...] = ()
