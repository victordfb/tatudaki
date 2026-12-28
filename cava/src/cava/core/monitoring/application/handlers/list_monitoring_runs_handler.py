from cava.core.monitoring.application.handlers.run_views import to_run_view
from cava.core.monitoring.application.ports.monitoring_run_repository import MonitoringRunRepository
from cava.core.monitoring.application.queries.list_monitoring_runs import InvalidMonitoringQuery, ListMonitoringRuns
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.result import Err, Ok, Result


class ListMonitoringRunsHandler:
    def __init__(self, runs: MonitoringRunRepository) -> None:
        self._runs = runs

    def handle(self, request: ListMonitoringRuns) -> Result[tuple[MonitoringRunView, ...], InvalidMonitoringQuery]:
        if request.limit < 1:
            return Err(InvalidMonitoringQuery((f"the limit must be at least 1, got {request.limit}",)))
        return Ok(tuple(to_run_view(run) for run in self._runs.list_recent(request.limit)))
