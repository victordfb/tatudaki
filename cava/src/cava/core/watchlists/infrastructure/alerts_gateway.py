import logging
from collections.abc import Mapping

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.queries.list_alerts import ListAlerts
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.alert_gateway import PayloadValue

_OPEN_ALERTS_LIMIT = 10_000

_logger = logging.getLogger(__name__)


class AlertsGateway:
    """Raises, clears and reads alerts through the alerts context; it takes the mediator so it can be built first."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def raise_alert(self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue]) -> str:
        match self._mediator.send(RaiseAlert(alert_type, subject, title, dict(payload))):
            case Ok(raised):
                return raised.outcome
            case Err(error):
                raise RuntimeError(f"cannot raise the alert {alert_type} {subject}: {error.message}")

    def clear_alert(self, alert_type: str, subject: str) -> bool:
        match self._mediator.send(ClearAlert(alert_type, subject)):
            case Ok(cleared):
                return cleared.cleared
            case Err(error):
                raise RuntimeError(f"cannot clear the alert {alert_type} {subject}: {error.message}")

    def open_subjects(self, alert_type: str) -> tuple[str, ...]:
        match self._mediator.send(ListAlerts(limit=_OPEN_ALERTS_LIMIT, open_only=True, alert_type=alert_type)):
            case Ok(views):
                if len(views) >= _OPEN_ALERTS_LIMIT:
                    _logger.warning("The open %s alerts reached the read limit of %s", alert_type, _OPEN_ALERTS_LIMIT)
                return tuple(view.subject for view in views)
            case Err(error):
                raise RuntimeError(f"cannot read the open {alert_type} alerts: {error.message}")
