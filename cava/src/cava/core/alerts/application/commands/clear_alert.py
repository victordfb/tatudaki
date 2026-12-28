from dataclasses import dataclass

from cava.core.alerts.application.commands.raise_alert import InvalidAlert
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class AlertCleared:
    cleared: bool  # False: there was no open alert


@dataclass(frozen=True, slots=True)
class ClearAlert(Command[AlertCleared, InvalidAlert]):
    """The condition stopped holding; the next occurrence is a new alert."""

    type: str
    subject: str
