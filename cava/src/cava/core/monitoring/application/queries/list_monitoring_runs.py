from dataclasses import dataclass

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.messaging import Query


@dataclass(frozen=True, slots=True)
class InvalidMonitoringQuery:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid monitoring query: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class ListMonitoringRuns(Query[tuple[MonitoringRunView, ...], InvalidMonitoringQuery]):
    """The history, newest first (by due time, then id), skipped runs included."""

    limit: int = 50
