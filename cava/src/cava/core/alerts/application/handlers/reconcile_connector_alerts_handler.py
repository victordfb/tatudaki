import logging
from typing import Never

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.commands.reconcile_connector_alerts import (
    AlertRef,
    ConnectorAlertsReconciled,
    ReconcileConnectorAlerts,
)
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.ports.connector_health_source import ConnectorHealthReading, ConnectorHealthSource
from cava.core.alerts.domain.alert import AlertType
from cava.core.alerts.domain.connector_alert import (
    CONNECTOR_ALERT_TYPES,
    blocked_title,
    failing_title,
    wanted_connector_alert,
)
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class ReconcileConnectorAlertsHandler:
    def __init__(
        self, raise_alert: RaiseAlertHandler, clear_alert: ClearAlertHandler, health: ConnectorHealthSource
    ) -> None:
        self._raise_alert = raise_alert
        self._clear_alert = clear_alert
        self._health = health

    def handle(self, request: ReconcileConnectorAlerts) -> Result[ConnectorAlertsReconciled, Never]:
        raised: list[AlertRef] = []
        cleared: list[AlertRef] = []
        for reading in self._health.current():
            try:
                self._reconcile(reading, raised, cleared)
            except Exception:
                _logger.exception("Could not reconcile the connector alerts of the source %s", reading.source)
        return Ok(ConnectorAlertsReconciled(tuple(raised), tuple(cleared)))

    def _reconcile(self, reading: ConnectorHealthReading, raised: list[AlertRef], cleared: list[AlertRef]) -> None:
        wanted = wanted_connector_alert(reading.health)
        for alert_type in CONNECTOR_ALERT_TYPES:
            reference = AlertRef(alert_type.value, reading.source)
            if alert_type is wanted:
                if self._raise(alert_type, reading):
                    raised.append(reference)
            elif self._clear(alert_type, reading):
                cleared.append(reference)

    def _raise(self, alert_type: AlertType, reading: ConnectorHealthReading) -> bool:
        title = (
            failing_title(reading.name) if alert_type is AlertType.CONNECTOR_FAILING else blocked_title(reading.name)
        )
        payload = {
            "source": reading.source,
            "name": reading.name,
            "reason": reading.reason,
            "since": None if reading.since is None else reading.since.isoformat(),
        }
        match self._raise_alert.handle(RaiseAlert(alert_type.value, reading.source, title, payload)):
            case Ok(result):
                return result.outcome == "raised"
            case Err(invalid):
                raise ValueError(invalid.message)

    def _clear(self, alert_type: AlertType, reading: ConnectorHealthReading) -> bool:
        match self._clear_alert.handle(ClearAlert(alert_type.value, reading.source)):
            case Ok(result):
                return result.cleared
            case Err(invalid):
                raise ValueError(invalid.message)
