from dataclasses import dataclass
from typing import Never

from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class AlertRef:
    type: str
    subject: str


@dataclass(frozen=True, slots=True)
class ConnectorAlertsReconciled:
    raised: tuple[AlertRef, ...]
    cleared: tuple[AlertRef, ...]


@dataclass(frozen=True, slots=True)
class ReconcileConnectorAlerts(Command[ConnectorAlertsReconciled, Never]):
    """Makes the open connector alerts match the stored health of every registered source; idempotent."""
