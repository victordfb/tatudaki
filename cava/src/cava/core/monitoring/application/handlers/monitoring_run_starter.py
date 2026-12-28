import logging
from datetime import datetime

from cava.core.monitoring.application.handlers.run_views import to_run_view
from cava.core.monitoring.application.ports.monitoring_run_repository import MonitoringRunRepository
from cava.core.monitoring.application.ports.run_gate import RunGate
from cava.core.monitoring.application.ports.run_launcher import RunLauncher
from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.monitoring_run import FAILURE_UNEXPECTED, MonitoringRun, SkipReason
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.shared_kernel.clock import Clock

_logger = logging.getLogger(__name__)


class MonitoringRunStarter:
    """Starts a due run, or records it as skipped when the gate says another run is going (BR-MON-2)."""

    def __init__(
        self,
        runs: MonitoringRunRepository,
        gate: RunGate,
        launcher: RunLauncher,
        listener: RunListener,
        clock: Clock,
    ) -> None:
        self._runs = runs
        self._gate = gate
        self._launcher = launcher
        self._listener = listener
        self._clock = clock

    def request(self, trigger: Trigger, due_at: datetime) -> MonitoringRunView:
        if not self._gate.try_acquire():
            skipped = MonitoringRun.skipped(trigger, due_at, SkipReason.OVERLAP)
            self._runs.add(skipped)
            view = to_run_view(skipped)
            notify(self._listener, view)
            return view
        try:
            run = MonitoringRun.due(trigger, due_at).started(self._clock.now())
            self._runs.add(run)
        except BaseException:
            self._gate.release()
            raise
        try:
            self._launcher.launch(run.run_id.value)
        except Exception as error:
            _logger.exception("The monitoring run %s could not be launched", run.run_id.value)
            return self._launch_failed(run, error)
        return to_run_view(run)

    def _launch_failed(self, run: MonitoringRun, error: Exception) -> MonitoringRunView:
        try:
            failed = run.finish(
                self._clock.now(),
                failure_kind=FAILURE_UNEXPECTED,
                failure_detail=f"{type(error).__name__} while launching the run",
            )
            self._runs.save(failed)
        finally:
            self._gate.release()
        view = to_run_view(failed)
        notify(self._listener, view)
        return view


def notify(listener: RunListener, view: MonitoringRunView) -> None:
    try:
        listener.run_finished(view)
    except Exception:
        _logger.exception("The run listener failed for the monitoring run %s", view.run_id)
