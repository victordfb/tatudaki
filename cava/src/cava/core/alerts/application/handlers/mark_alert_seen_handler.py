from cava.core.alerts.application.commands.mark_alert_seen import AlertSeen, MarkAlertSeen, UnknownAlert
from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.domain.alert import AlertId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class MarkAlertSeenHandler:
    def __init__(self, alerts: AlertRepository, clock: Clock) -> None:
        self._alerts = alerts
        self._clock = clock

    def handle(self, request: MarkAlertSeen) -> Result[AlertSeen, UnknownAlert]:
        alert = self._alerts.get(AlertId(request.alert_id))
        if alert is None:
            return Err(UnknownAlert(request.alert_id))
        seen = alert.seen(self._clock.now())
        if seen is not alert:
            self._alerts.save_seen(seen)
        assert seen.seen_at is not None
        return Ok(AlertSeen(request.alert_id, seen.seen_at))
