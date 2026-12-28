from datetime import datetime
from typing import Protocol

from cava.core.alerts.domain.alert import Alert, AlertId, AlertType
from cava.core.alerts.domain.alert_delivery import AlertDelivery


class AlertRepository(Protocol):
    def add_if_none_open(self, alert: Alert) -> bool:
        """Stores the alert unless an open one with the same type and subject exists; False: nothing stored."""
        ...

    def clear_open(self, type: AlertType, subject: str, at: datetime) -> bool:
        """Closes the open alert of the type and subject; False: there was none."""
        ...

    def get(self, alert_id: AlertId) -> Alert | None: ...

    def save_seen(self, alert: Alert) -> None:
        """Keeps the first seen instant."""
        ...

    def record_delivery(self, delivery: AlertDelivery) -> None: ...

    def list_recent(
        self, unseen_only: bool, limit: int, open_only: bool = False, alert_type: AlertType | None = None
    ) -> tuple[Alert, ...]:
        """Newest first: raised_at descending, then id descending."""
        ...

    def deliveries_of(self, alert_ids: tuple[AlertId, ...]) -> tuple[AlertDelivery, ...]: ...
