import logging

from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView

_logger = logging.getLogger(__name__)


class CompositeRunListener:
    """Tells each listener in order; one failing never stops the next nor changes the run."""

    def __init__(self, *listeners: RunListener) -> None:
        self._listeners = listeners

    def run_finished(self, run: MonitoringRunView) -> None:
        for listener in self._listeners:
            try:
                listener.run_finished(run)
            except Exception:
                _logger.exception("The run listener %s failed for the run %s", type(listener).__name__, run.run_id)
