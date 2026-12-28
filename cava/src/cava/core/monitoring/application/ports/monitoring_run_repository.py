from datetime import datetime
from typing import Protocol

from cava.core.monitoring.domain.monitoring_run import MonitoringRun, MonitoringRunId


class MonitoringRunRepository(Protocol):
    """Runs are never deleted, and a finished run never changes (BR-MON-5)."""

    def add(self, run: MonitoringRun) -> None:
        """A run that is running, or one that was skipped."""
        ...

    def save(self, run: MonitoringRun) -> None:
        """Stores the end of a run that is stored as running, with its results; raises when it is not."""
        ...

    def get(self, run_id: MonitoringRunId) -> MonitoringRun | None: ...

    def list_recent(self, limit: int) -> tuple[MonitoringRun, ...]:
        """Newest first: due_at descending, then id descending."""
        ...

    def running(self) -> tuple[MonitoringRun, ...]: ...

    def latest_due_at(self) -> datetime | None:
        """The latest due time of any run, skipped ones included."""
        ...

    def latest_completed(self) -> MonitoringRun | None:
        """The completed or partially failed run that started last."""
        ...
