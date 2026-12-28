import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from cava.core.monitoring.domain.schedule import Trigger
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class MonitoringRunId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> MonitoringRunId:
        return cls(uuid.uuid7())


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIALLY_FAILED = "partially_failed"
    FAILED = "failed"
    SKIPPED = "skipped"


class SkipReason(StrEnum):
    OVERLAP = "overlap"  # another run was still going


class SourceStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class ListOutcome(StrEnum):
    REPLANNED = "replanned"
    FAILED = "failed"
    NOT_RUN = "not_run"


FAILURE_INTERRUPTED = "interrupted"
FAILURE_UNEXPECTED = "unexpected"
FAILURE_INVALID_REQUEST = "invalid_request"


@dataclass(frozen=True, slots=True)
class SourceResult:
    """What one source gave in a run."""

    source: str
    status: SourceStatus
    snapshots: int = 0  # suspect ones included
    suspect_snapshots: int = 0
    closed_listings: int = 0
    failed_reads: int = 0
    failure_kind: str | None = None
    failure_detail: str | None = None
    health: str | None = None

    def __post_init__(self) -> None:
        if (self.status is SourceStatus.FAILED) != (self.failure_kind is not None):
            raise ValueError(f"source {self.source}: a failure kind goes with a failed result, and only with it")


@dataclass(frozen=True, slots=True)
class ListResult:
    """What re-optimizing one saved list gave in a run."""

    shopping_list_id: uuid.UUID
    name: str
    outcome: ListOutcome
    buy_plan_id: uuid.UUID | None = None
    real_total: Money | None = None
    is_complete: bool | None = None
    failure_kind: str | None = None
    failure_detail: str | None = None

    def __post_init__(self) -> None:
        replanned = self.outcome is ListOutcome.REPLANNED
        if replanned != (self.buy_plan_id is not None and self.real_total is not None and self.is_complete is not None):
            raise ValueError(f"list {self.name}: a plan id, total and completeness go with a replanned result only")
        if (self.outcome is ListOutcome.FAILED) != (self.failure_kind is not None):
            raise ValueError(f"list {self.name}: a failure kind goes with a failed result, and only with it")

    @classmethod
    def replanned(
        cls, shopping_list_id: uuid.UUID, name: str, buy_plan_id: uuid.UUID, real_total: Money, *, is_complete: bool
    ) -> ListResult:
        return cls(shopping_list_id, name, ListOutcome.REPLANNED, buy_plan_id, real_total, is_complete)

    @classmethod
    def failed(
        cls, shopping_list_id: uuid.UUID, name: str, failure_kind: str, failure_detail: str | None = None
    ) -> ListResult:
        return cls(shopping_list_id, name, ListOutcome.FAILED, failure_kind=failure_kind, failure_detail=failure_detail)

    @classmethod
    def not_run(cls, shopping_list_id: uuid.UUID, name: str) -> ListResult:
        return cls(shopping_list_id, name, ListOutcome.NOT_RUN)


@dataclass(frozen=True, slots=True)
class MonitoringRun:
    """One pass of the schedule, kept for good once finished (BR-MON-5)."""

    run_id: MonitoringRunId
    trigger: Trigger
    status: RunStatus
    due_at: datetime  # the slot it is for; a catch-up run is due when it is asked for
    started_at: datetime | None = None
    finished_at: datetime | None = None
    skip_reason: SkipReason | None = None
    failure_kind: str | None = None
    failure_detail: str | None = None
    sources: tuple[SourceResult, ...] = ()
    lists: tuple[ListResult, ...] = ()

    def __post_init__(self) -> None:
        for name, instant in (("due", self.due_at), ("started", self.started_at), ("finished", self.finished_at)):
            if instant is not None and (instant.tzinfo is None or instant.utcoffset() is None):
                raise ValueError(f"the run {self.run_id.value} {name} at a naive datetime {instant.isoformat()}")
        match self.status:
            case RunStatus.SKIPPED:
                if self.skip_reason is None:
                    raise ValueError("a skipped run has a reason")
                if self.started_at or self.finished_at or self.sources or self.lists or self.failure_kind:
                    raise ValueError("a skipped run did nothing")
            case RunStatus.RUNNING:
                if self.finished_at is not None or self.sources or self.lists or self.failure_kind:
                    raise ValueError("a running run has no results yet")
                if self.skip_reason is not None:
                    raise ValueError("only a skipped run has a skip reason")
            case _:
                if self.started_at is None or self.finished_at is None:
                    raise ValueError(f"a {self.status.value} run has both a start and an end")
                if self.skip_reason is not None:
                    raise ValueError("only a skipped run has a skip reason")

    @classmethod
    def due(cls, trigger: Trigger, due_at: datetime, run_id: MonitoringRunId | None = None) -> MonitoringRun:
        return cls(run_id or MonitoringRunId.new(), trigger, RunStatus.RUNNING, due_at)

    @classmethod
    def skipped(
        cls, trigger: Trigger, due_at: datetime, reason: SkipReason, run_id: MonitoringRunId | None = None
    ) -> MonitoringRun:
        return cls(run_id or MonitoringRunId.new(), trigger, RunStatus.SKIPPED, due_at, skip_reason=reason)

    def started(self, at: datetime) -> MonitoringRun:
        if self.status is not RunStatus.RUNNING or self.started_at is not None:
            raise ValueError(f"the run {self.run_id.value} cannot start: it is {self.status.value}")
        return replace(self, started_at=at)

    def finish(
        self,
        at: datetime,
        sources: tuple[SourceResult, ...] = (),
        lists: tuple[ListResult, ...] = (),
        failure_kind: str | None = None,
        failure_detail: str | None = None,
    ) -> MonitoringRun:
        """Ends a running run. Failed: no source completed (or collection could not run); partially failed: a source,
        a list or a stage failed; completed: nothing failed, also with nothing to collect."""
        if self.status is not RunStatus.RUNNING:
            raise ValueError(f"the run {self.run_id.value} cannot finish: it is {self.status.value}")
        any_completed = any(source.status is SourceStatus.COMPLETED for source in sources)
        if not any_completed and (sources or failure_kind is not None):
            status = RunStatus.FAILED
        elif (
            failure_kind is not None
            or any(source.status is SourceStatus.FAILED for source in sources)
            or any(result.outcome is not ListOutcome.REPLANNED for result in lists)
        ):
            status = RunStatus.PARTIALLY_FAILED
        else:
            status = RunStatus.COMPLETED
        return replace(
            self,
            status=status,
            finished_at=at,
            sources=sources,
            lists=lists,
            failure_kind=failure_kind,
            failure_detail=failure_detail,
        )

    def interrupted(self, at: datetime) -> MonitoringRun:
        """A run the app died in: failed, with the results nobody saved lost."""
        started = self if self.started_at is not None else self.started(at)
        return started.finish(
            at, failure_kind=FAILURE_INTERRUPTED, failure_detail="the app stopped before the run finished"
        )

    @property
    def counts_as_completed(self) -> bool:
        return self.status in (RunStatus.COMPLETED, RunStatus.PARTIALLY_FAILED)
