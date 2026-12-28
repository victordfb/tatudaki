from cava.core.monitoring.domain.schedule import RunTimes


class StaticScheduleSettings:
    def __init__(self, run_times: RunTimes) -> None:
        self._run_times = run_times

    def run_times(self) -> RunTimes:
        return self._run_times
