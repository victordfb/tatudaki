from typing import Protocol

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView


class RunListener(Protocol):
    """The seam of the alerts (#31): told of each run that ended or was skipped."""

    def run_finished(self, run: MonitoringRunView) -> None: ...


class NoRunListener:
    def run_finished(self, run: MonitoringRunView) -> None:
        return None
