import threading
from collections.abc import Callable
from datetime import datetime

from cava.core.alerts.domain.alert import Alert, AlertId, AlertType
from cava.core.alerts.domain.alert_delivery import AlertDelivery


class InMemoryAlertRepository:
    def __init__(self) -> None:
        self._alerts: dict[AlertId, Alert] = {}
        self._deliveries: list[AlertDelivery] = []
        self._lock = threading.Lock()

    def add_if_none_open(self, alert: Alert) -> bool:
        with self._lock:
            if any(a.is_open and (a.type, a.subject) == (alert.type, alert.subject) for a in self._alerts.values()):
                return False
            self._alerts[alert.alert_id] = alert
            return True

    def clear_open(self, type: AlertType, subject: str, at: datetime) -> bool:
        with self._lock:
            for alert in self._alerts.values():
                if alert.is_open and (alert.type, alert.subject) == (type, subject.strip()):
                    self._alerts[alert.alert_id] = alert.cleared(at)
                    return True
            return False

    def get(self, alert_id: AlertId) -> Alert | None:
        with self._lock:
            return self._alerts.get(alert_id)

    def save_seen(self, alert: Alert) -> None:
        with self._lock:
            stored = self._alerts[alert.alert_id]
            if alert.seen_at is not None:
                self._alerts[alert.alert_id] = stored.seen(alert.seen_at)

    def record_delivery(self, delivery: AlertDelivery) -> None:
        with self._lock:
            self._deliveries.append(delivery)

    def list_recent(
        self, unseen_only: bool, limit: int, open_only: bool = False, alert_type: AlertType | None = None
    ) -> tuple[Alert, ...]:
        with self._lock:
            alerts = [
                a
                for a in self._alerts.values()
                if (not unseen_only or a.seen_at is None)
                and (not open_only or a.is_open)
                and (alert_type is None or a.type is alert_type)
            ]
        alerts.sort(key=lambda a: (a.raised_at, a.alert_id.value), reverse=True)
        return tuple(alerts[:limit])

    def deliveries_of(self, alert_ids: tuple[AlertId, ...]) -> tuple[AlertDelivery, ...]:
        with self._lock:
            return tuple(d for d in self._deliveries if d.alert_id in alert_ids)


class FakeAlertChannel:
    """Records what it was sent; `failure` makes `send` raise it, `before_send` runs first (to inspect state)."""

    def __init__(
        self,
        channel_id: str = "fake",
        failure: Exception | None = None,
        before_send: Callable[[Alert], None] | None = None,
    ) -> None:
        self.channel_id = channel_id
        self.sent: list[Alert] = []
        self.failure = failure
        self.before_send = before_send

    def send(self, alert: Alert) -> None:
        if self.before_send is not None:
            self.before_send(alert)
        if self.failure is not None:
            raise self.failure
        self.sent.append(alert)
