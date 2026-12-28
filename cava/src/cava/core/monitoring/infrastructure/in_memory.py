import threading
from datetime import datetime
from uuid import UUID

from cava.core.monitoring.domain.monitoring_run import MonitoringRun, MonitoringRunId, RunStatus
from cava.core.monitoring.domain.watched_product import WatchedProduct


class InMemoryWatchedProductRepository:
    def __init__(self) -> None:
        self._products: dict[UUID, WatchedProduct] = {}

    def watch(self, product: WatchedProduct) -> None:
        self._products.setdefault(product.product_id, product)

    def list_all(self) -> tuple[WatchedProduct, ...]:
        return tuple(sorted(self._products.values(), key=lambda product: (product.watched_since, product.product_id)))


class InMemoryMonitoringRunRepository:
    def __init__(self) -> None:
        self._runs: dict[MonitoringRunId, MonitoringRun] = {}
        self._lock = threading.Lock()

    def add(self, run: MonitoringRun) -> None:
        if run.status not in (RunStatus.RUNNING, RunStatus.SKIPPED):
            raise ValueError(
                f"only a running or skipped run is added, the run {run.run_id.value} is {run.status.value}"
            )
        with self._lock:
            if run.run_id in self._runs:
                raise ValueError(f"the run {run.run_id.value} is already stored")
            self._runs[run.run_id] = run

    def save(self, run: MonitoringRun) -> None:
        with self._lock:
            stored = self._runs.get(run.run_id)
            if stored is None or stored.status is not RunStatus.RUNNING:
                state = "not stored" if stored is None else stored.status.value
                raise ValueError(f"the run {run.run_id.value} cannot be saved: it is {state}")
            self._runs[run.run_id] = run

    def get(self, run_id: MonitoringRunId) -> MonitoringRun | None:
        with self._lock:
            return self._runs.get(run_id)

    def list_recent(self, limit: int) -> tuple[MonitoringRun, ...]:
        """Newest first: due_at descending, then id descending (the MonitoringRunRepository contract)."""
        with self._lock:
            runs = sorted(self._runs.values(), key=lambda run: (run.due_at, run.run_id.value), reverse=True)
        return tuple(runs[:limit])

    def running(self) -> tuple[MonitoringRun, ...]:
        with self._lock:
            runs = [run for run in self._runs.values() if run.status is RunStatus.RUNNING]
        return tuple(sorted(runs, key=lambda run: (run.due_at, run.run_id.value)))

    def latest_due_at(self) -> datetime | None:
        with self._lock:
            return max((run.due_at for run in self._runs.values()), default=None)

    def latest_completed(self) -> MonitoringRun | None:
        with self._lock:
            completed = [run for run in self._runs.values() if run.counts_as_completed and run.started_at is not None]
        return max(completed, key=lambda run: (run.started_at or run.due_at, run.run_id.value), default=None)
