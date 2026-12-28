from typing import Never

from cava.core.shared_kernel.result import Ok, Result
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import (
    EvaluateWatchlistAlerts,
    WatchlistAlertsEvaluated,
)
from cava.core.watchlists.application.handlers.watchlist_alert_evaluator import WatchlistAlertEvaluator


class EvaluateWatchlistAlertsHandler:
    def __init__(self, evaluator: WatchlistAlertEvaluator) -> None:
        self._evaluator = evaluator

    def handle(self, request: EvaluateWatchlistAlerts) -> Result[WatchlistAlertsEvaluated, Never]:
        return Ok(self._evaluator.evaluate(request.run_started_at, request.lists))
