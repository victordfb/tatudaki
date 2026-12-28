from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

_DEFAULT_HOURS = (8, 11, 14, 17, 20)


class Trigger(StrEnum):
    SCHEDULED = "scheduled"  # a run time came
    CATCH_UP = "catch_up"  # the app started late, or several run times were pending at once
    MANUAL = "manual"  # a person asked


@dataclass(frozen=True, slots=True)
class RunTimes:
    """The times of day, in America/Sao_Paulo, at which a monitoring run is due (BR-MON-1)."""

    times: tuple[time, ...]

    def __post_init__(self) -> None:
        if not self.times:
            raise ValueError("a schedule needs at least one run time")
        if any(run_time.tzinfo is not None for run_time in self.times):
            raise ValueError("a run time is a local time of day, without a time zone")
        if len(set(self.times)) != len(self.times):
            raise ValueError("a run time is listed twice")
        object.__setattr__(self, "times", tuple(sorted(self.times)))

    @classmethod
    def default(cls) -> RunTimes:
        return cls(tuple(time(hour) for hour in _DEFAULT_HOURS))

    def slots_between(self, after: datetime, until: datetime) -> tuple[datetime, ...]:
        """The run times in (after, until], in order: a slot at `after` was already seen, one at `until` is due."""
        start, end = after.astimezone(BUSINESS_TIME_ZONE), until.astimezone(BUSINESS_TIME_ZONE)
        slots: list[datetime] = []
        day: date = start.date()
        while day <= end.date():
            for run_time in self.times:
                slot = datetime.combine(day, run_time, tzinfo=BUSINESS_TIME_ZONE)
                if start < slot <= end:
                    slots.append(slot)
            day += timedelta(days=1)
        return tuple(slots)
