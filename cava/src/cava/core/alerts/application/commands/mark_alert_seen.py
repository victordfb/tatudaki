from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class UnknownAlert:
    alert_id: UUID

    @property
    def message(self) -> str:
        return f"alert {self.alert_id} does not exist"


@dataclass(frozen=True, slots=True)
class AlertSeen:
    alert_id: UUID
    seen_at: datetime


@dataclass(frozen=True, slots=True)
class MarkAlertSeen(Command[AlertSeen, UnknownAlert]):
    """Sets the seen instant once; a second call keeps the first."""

    alert_id: UUID
