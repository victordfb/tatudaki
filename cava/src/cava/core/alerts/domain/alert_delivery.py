from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from cava.core.alerts.domain.alert import AlertId


class DeliveryStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class AlertDelivery:
    alert_id: AlertId
    channel_id: str
    status: DeliveryStatus
    failure_type: str | None  # the exception's type name only, never its message
    attempted_at: datetime
