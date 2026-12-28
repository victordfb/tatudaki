from dataclasses import dataclass
from typing import Never

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class ScheduleTicked:
    interrupted_runs: int  # runs left running by an app that died, now failed
    run: MonitoringRunView | None  # the run this tick started or skipped; None: nothing was due


@dataclass(frozen=True, slots=True)
class TickSchedule(Command[ScheduleTicked, Never]):
    """Looks at the clock: starts the run that is due, or records it as skipped when another is going."""

    starting: bool = False  # the app has just started: close dead runs, and catch up (BR-MON-2)
