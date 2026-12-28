from dataclasses import dataclass
from datetime import datetime

from cava.core.monitoring.domain.schedule import RunTimes, Trigger


@dataclass(frozen=True, slots=True)
class DueRun:
    trigger: Trigger
    due_at: datetime


def decide_due_run(
    times: RunTimes,
    now: datetime,
    cursor: datetime | None,
    last_completed_started_at: datetime | None,
    *,
    starting: bool,
) -> DueRun | None:
    """Which run, if any, is due at `now`.

    `cursor` is the latest due time in the history, skipped runs included: a slot at or before it is never started
    again. On start (BR-MON-2) a run is due when nothing ever completed or a run time has passed since the last
    completed run began; one run, whatever number of run times were missed.
    """
    if starting:
        if last_completed_started_at is None or times.slots_between(last_completed_started_at, now):
            return DueRun(Trigger.CATCH_UP, now)
        return None
    if cursor is None:
        return None
    pending = times.slots_between(cursor, now)
    if not pending:
        return None
    if len(pending) == 1:
        return DueRun(Trigger.SCHEDULED, pending[0])
    return DueRun(Trigger.CATCH_UP, now)
