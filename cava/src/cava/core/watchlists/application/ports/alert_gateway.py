from collections.abc import Mapping
from typing import Protocol

type PayloadValue = str | int | bool | None


class AlertGateway(Protocol):
    """The alerts the rules raise and clear; a failure raises an exception, which the evaluator logs."""

    def raise_alert(self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue]) -> str:
        """ "raised", or "suppressed" when an open alert of the type and subject exists."""
        ...

    def clear_alert(self, alert_type: str, subject: str) -> bool:
        """False: there was no open alert."""
        ...

    def open_subjects(self, alert_type: str) -> tuple[str, ...]: ...
