import logging
from collections.abc import Sequence

from cava.core.alerts.application.commands.raise_alert import AlertRaised, ChannelOutcome, InvalidAlert, RaiseAlert
from cava.core.alerts.application.ports.alert_channel import AlertChannel
from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.domain.alert import Alert, parse_alert_type
from cava.core.alerts.domain.alert_delivery import AlertDelivery, DeliveryStatus
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class RaiseAlertHandler:
    def __init__(self, alerts: AlertRepository, channels: Sequence[AlertChannel], clock: Clock) -> None:
        self._alerts = alerts
        self._channels = tuple(channels)
        self._clock = clock

    def handle(self, request: RaiseAlert) -> Result[AlertRaised, InvalidAlert]:
        alert_type = parse_alert_type(request.type)
        if alert_type is None:
            return Err(InvalidAlert((f"unknown alert type '{request.type}'",)))
        match Alert.raised(alert_type, request.subject, request.title, request.payload, self._clock.now()):
            case Err(reason):
                return Err(InvalidAlert((reason,)))
            case Ok(alert):
                pass
        if not self._alerts.add_if_none_open(alert):
            return Ok(AlertRaised("suppressed", None, ()))
        outcomes = tuple(self._deliver(alert, channel) for channel in self._channels)
        return Ok(AlertRaised("raised", alert.alert_id.value, outcomes))

    def _deliver(self, alert: Alert, channel: AlertChannel) -> ChannelOutcome:
        failure_type: str | None = None
        try:
            channel.send(alert)
        except Exception as error:
            failure_type = type(error).__name__
            _logger.exception("The channel %s failed to send the alert %s", channel.channel_id, alert.alert_id.value)
        status = DeliveryStatus.SENT if failure_type is None else DeliveryStatus.FAILED
        try:
            self._alerts.record_delivery(
                AlertDelivery(alert.alert_id, channel.channel_id, status, failure_type, self._clock.now())
            )
        except Exception:
            _logger.exception(
                "Could not record the delivery of the alert %s by %s", alert.alert_id.value, channel.channel_id
            )
        return ChannelOutcome(channel.channel_id, status.value, failure_type)
