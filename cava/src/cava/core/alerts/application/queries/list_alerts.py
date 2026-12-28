from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.alerts.application.commands.raise_alert import PayloadValue
from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives and datetimes only.


@dataclass(frozen=True, slots=True)
class InvalidAlertQuery:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid alert query: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class AlertDeliveryView:
    channel_id: str
    status: str  # "sent" or "failed"
    failure_type: str | None
    attempted_at: datetime  # aware, America/Sao_Paulo


@dataclass(frozen=True, slots=True)
class AlertView:
    alert_id: UUID
    type: str
    subject: str
    title: str
    payload: Mapping[str, PayloadValue]
    raised_at: datetime  # aware, America/Sao_Paulo
    seen_at: datetime | None
    cleared_at: datetime | None  # None: the condition still holds
    deliveries: tuple[AlertDeliveryView, ...]


@dataclass(frozen=True, slots=True)
class ListAlerts(Query[tuple[AlertView, ...], InvalidAlertQuery]):
    """The in-app list, newest first (by raised time, then id)."""

    unseen_only: bool = False
    limit: int = 100
    open_only: bool = False  # leaves out the cleared alerts
    alert_type: str | None = None  # only this type, such as "price_below_target"
