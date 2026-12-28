from typing import Never

from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.handlers.monitoring_run_starter import MonitoringRunStarter
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Ok, Result


class RunMonitoringNowHandler:
    def __init__(self, starter: MonitoringRunStarter, clock: Clock) -> None:
        self._starter = starter
        self._clock = clock

    def handle(self, request: RunMonitoringNow) -> Result[MonitoringRunView, Never]:
        return Ok(self._starter.request(Trigger.MANUAL, self._clock.now()))
