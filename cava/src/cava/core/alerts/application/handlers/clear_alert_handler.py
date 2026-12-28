from cava.core.alerts.application.commands.clear_alert import AlertCleared, ClearAlert
from cava.core.alerts.application.commands.raise_alert import InvalidAlert
from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.domain.alert import normalized_subject, parse_alert_type
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class ClearAlertHandler:
    def __init__(self, alerts: AlertRepository, clock: Clock) -> None:
        self._alerts = alerts
        self._clock = clock

    def handle(self, request: ClearAlert) -> Result[AlertCleared, InvalidAlert]:
        alert_type = parse_alert_type(request.type)
        if alert_type is None:
            return Err(InvalidAlert((f"unknown alert type '{request.type}'",)))
        subject = normalized_subject(request.subject)
        if not subject:
            return Err(InvalidAlert(("the alert subject cannot be blank",)))
        return Ok(AlertCleared(self._alerts.clear_open(alert_type, subject, self._clock.now())))
