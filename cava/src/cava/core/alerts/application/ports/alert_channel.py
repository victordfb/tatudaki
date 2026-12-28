from typing import Protocol

from cava.core.alerts.domain.alert import Alert


class AlertChannelUnavailable(Exception):  # noqa: N818
    """The channel cannot work on this machine."""


class AlertChannelFailure(Exception):  # noqa: N818
    """The channel tried and did not deliver."""


class AlertChannel(Protocol):
    channel_id: str

    def send(self, alert: Alert) -> None: ...
