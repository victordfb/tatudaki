from dataclasses import dataclass
from uuid import UUID

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class UnknownMonitoringRun:
    run_id: UUID

    @property
    def message(self) -> str:
        return f"unknown monitoring run: {self.run_id}"


@dataclass(frozen=True, slots=True)
class ExecuteMonitoringRun(Command[MonitoringRunView, UnknownMonitoringRun]):
    """Does the work of a run that has started; the launcher sends it, on the thread of work of that run."""

    run_id: UUID
