from typing import Never

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import (
    EvaluateWatchlistAlerts,
    ListOutcome,
    WatchlistAlertsEvaluated,
)

_RUNS_WITH_NEW_DATA = frozenset({"completed", "partially_failed"})


class WatchlistAlertListener:
    """The `RunListener` of the watchlist rules: only a run that collected and re-optimized has new data (BR-MON-8)."""

    def __init__(self, evaluate: RequestHandler[EvaluateWatchlistAlerts, WatchlistAlertsEvaluated, Never]) -> None:
        self._evaluate = evaluate

    def run_finished(self, run: MonitoringRunView) -> None:
        if run.status not in _RUNS_WITH_NEW_DATA or run.started_at is None:
            return
        replanned = tuple(
            ListOutcome(result.shopping_list_id, result.name, result.buy_plan_id)
            for result in run.lists
            if result.outcome == "replanned" and result.buy_plan_id is not None
        )
        match self._evaluate.handle(EvaluateWatchlistAlerts(run.started_at, replanned)):
            case Ok(_):
                return
            case Err(impossible):
                raise RuntimeError(f"unexpected failure evaluating the watchlist alerts: {impossible}")
