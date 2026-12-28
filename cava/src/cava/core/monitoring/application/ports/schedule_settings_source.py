from typing import Protocol

from cava.core.monitoring.domain.schedule import RunTimes


class ScheduleSettingsSource(Protocol):
    def run_times(self) -> RunTimes: ...
