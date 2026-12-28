import logging
from typing import Never

from cava.core.monitoring.application.commands.tick_schedule import ScheduleTicked, TickSchedule
from cava.core.monitoring.application.handlers.monitoring_run_starter import MonitoringRunStarter
from cava.core.monitoring.application.ports.monitoring_run_repository import MonitoringRunRepository
from cava.core.monitoring.application.ports.schedule_settings_source import ScheduleSettingsSource
from cava.core.monitoring.domain.due_run import decide_due_run
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Ok, Result

_logger = logging.getLogger(__name__)


class TickScheduleHandler:
    def __init__(
        self,
        runs: MonitoringRunRepository,
        starter: MonitoringRunStarter,
        settings: ScheduleSettingsSource,
        clock: Clock,
    ) -> None:
        self._runs = runs
        self._starter = starter
        self._settings = settings
        self._clock = clock

    def handle(self, request: TickSchedule) -> Result[ScheduleTicked, Never]:
        now = self._clock.now()
        interrupted = self._close_dead_runs() if request.starting else 0
        last_completed = self._runs.latest_completed()
        due = decide_due_run(
            self._settings.run_times(),
            now,
            self._runs.latest_due_at(),
            None if last_completed is None else last_completed.started_at,
            starting=request.starting,
        )
        view = None if due is None else self._starter.request(due.trigger, due.due_at)
        return Ok(ScheduleTicked(interrupted, view))

    def _close_dead_runs(self) -> int:
        dead_runs = self._runs.running()
        for run in dead_runs:
            _logger.warning("The monitoring run %s was left running by an app that stopped", run.run_id.value)
            self._runs.save(run.interrupted(self._clock.now()))
        return len(dead_runs)
