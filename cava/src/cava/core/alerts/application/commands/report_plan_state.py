from dataclasses import dataclass
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never alerts-domain types.


@dataclass(frozen=True, slots=True)
class PlanStateReported:
    raised: tuple[str, ...]  # alert types raised now
    cleared: tuple[str, ...]  # alert types cleared now


@dataclass(frozen=True, slots=True)
class ReportPlanState(Command[PlanStateReported, Never]):
    """Raises and clears the plan alerts of a list from its Current plan (BR-MON-11).

    `ready` raises `plan_ready`, `new_version` raises `plan_version`; every event syncs `deadline_not_met` and
    `plan_incomplete` with the plan. A failing alert never fails the caller (BR-MON-13).
    """

    shopping_list_id: UUID
    shopping_list_name: str
    version: int
    deadline_met: bool | None
    is_complete: bool
    event: Literal["ready", "new_version", "checked"]
    previous_version: int | None = None
    previous_real_total: str | None = None  # decimal text, e.g. "9800.00"
    real_total: str | None = None
    reasons: tuple[str, ...] = ()
