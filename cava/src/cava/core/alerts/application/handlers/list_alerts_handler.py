from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.application.queries.list_alerts import (
    AlertDeliveryView,
    AlertView,
    InvalidAlertQuery,
    ListAlerts,
)
from cava.core.alerts.domain.alert import Alert, parse_alert_type
from cava.core.alerts.domain.alert_delivery import AlertDelivery
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.result import Err, Ok, Result


class ListAlertsHandler:
    def __init__(self, alerts: AlertRepository) -> None:
        self._alerts = alerts

    def handle(self, request: ListAlerts) -> Result[tuple[AlertView, ...], InvalidAlertQuery]:
        if request.limit < 1:
            return Err(InvalidAlertQuery((f"the limit must be at least 1, got {request.limit}",)))
        alert_type = None
        if request.alert_type is not None:
            alert_type = parse_alert_type(request.alert_type)
            if alert_type is None:
                return Err(InvalidAlertQuery((f"unknown alert type '{request.alert_type}'",)))
        alerts = self._alerts.list_recent(request.unseen_only, request.limit, request.open_only, alert_type)
        deliveries = self._alerts.deliveries_of(tuple(alert.alert_id for alert in alerts))
        return Ok(tuple(_view_of(alert, deliveries) for alert in alerts))


def _view_of(alert: Alert, deliveries: tuple[AlertDelivery, ...]) -> AlertView:
    own = sorted((d for d in deliveries if d.alert_id == alert.alert_id), key=lambda d: (d.attempted_at, d.channel_id))
    return AlertView(
        alert_id=alert.alert_id.value,
        type=alert.type.value,
        subject=alert.subject,
        title=alert.title,
        payload=dict(alert.payload),
        raised_at=in_business_time_zone(alert.raised_at),
        seen_at=None if alert.seen_at is None else in_business_time_zone(alert.seen_at),
        cleared_at=None if alert.cleared_at is None else in_business_time_zone(alert.cleared_at),
        deliveries=tuple(
            AlertDeliveryView(d.channel_id, d.status.value, d.failure_type, in_business_time_zone(d.attempted_at))
            for d in own
        ),
    )
