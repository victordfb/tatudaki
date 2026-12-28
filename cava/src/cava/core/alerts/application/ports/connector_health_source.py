from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ConnectorHealthReading:
    source: str
    name: str
    health: str | None  # "healthy", "failing" or "blocked"; None: never read
    reason: str | None
    since: datetime | None


class ConnectorHealthSource(Protocol):
    def current(self) -> tuple[ConnectorHealthReading, ...]: ...
