from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives, Money and datetimes only.


@dataclass(frozen=True, slots=True)
class SourceResultView:
    source: str
    status: str  # "completed" or "failed"
    snapshots: int
    suspect_snapshots: int
    closed_listings: int
    failed_reads: int
    failure_kind: str | None
    failure_detail: str | None
    health: str | None


@dataclass(frozen=True, slots=True)
class ListResultView:
    shopping_list_id: UUID
    name: str
    outcome: str  # "replanned", "failed" or "not_run"
    buy_plan_id: UUID | None
    real_total: Money | None
    is_complete: bool | None
    failure_kind: str | None
    failure_detail: str | None


@dataclass(frozen=True, slots=True)
class MonitoringRunView:
    run_id: UUID
    status: str  # "running", "completed", "partially_failed", "failed" or "skipped"
    trigger: str  # "scheduled", "catch_up" or "manual"
    due_at: datetime  # aware, America/Sao_Paulo
    started_at: datetime | None
    finished_at: datetime | None
    skip_reason: str | None
    failure_kind: str | None
    failure_detail: str | None
    sources: tuple[SourceResultView, ...]
    lists: tuple[ListResultView, ...]
