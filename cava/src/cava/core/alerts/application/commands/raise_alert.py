from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never alerts-domain types.

type PayloadValue = str | int | bool | None


@dataclass(frozen=True, slots=True)
class InvalidAlert:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid alert: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class ChannelOutcome:
    channel_id: str
    status: str  # "sent" or "failed"
    failure_type: str | None


@dataclass(frozen=True, slots=True)
class AlertRaised:
    outcome: str  # "raised" or "suppressed" (an open alert of the same type and subject exists)
    alert_id: UUID | None  # None when suppressed
    deliveries: tuple[ChannelOutcome, ...]


@dataclass(frozen=True, slots=True)
class RaiseAlert(Command[AlertRaised, InvalidAlert]):
    """Stores the alert first, then sends it to each enabled channel; a channel failing never fails this."""

    type: str
    subject: str
    title: str
    payload: Mapping[str, PayloadValue] = field(default_factory=dict)
