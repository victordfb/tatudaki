import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import in_business_time_zone

MAX_CONSECUTIVE_FAILED_READS = 3


@dataclass(frozen=True, slots=True)
class CollectionRunId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> CollectionRunId:
        return cls(uuid.uuid7())


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CollectionRun:
    """One pass over one source. One bad page does not end it; a source that stopped answering does (BR-COL-6).

    So does the first human check, because reading on would be working around it (BR-COL-8).
    """

    run_id: CollectionRunId
    source_id: SourceId
    started_at: datetime
    status: RunStatus = RunStatus.RUNNING
    failed_reads: int = 0
    failure: ConnectorFailure | None = None
    finished_at: datetime | None = None
    # Only needed while the run is in progress, so they are neither stored nor compared.
    _succeeded_reads: int = field(default=0, compare=False, repr=False)
    _consecutive_failed_reads: int = field(default=0, compare=False, repr=False)
    _last_failed_read: ConnectorFailure | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "started_at", in_business_time_zone(self.started_at))
        if self.finished_at is not None:
            object.__setattr__(self, "finished_at", in_business_time_zone(self.finished_at))
        if self.failed_reads < 0:
            raise ValueError(f"a run cannot have {self.failed_reads} failed reads")
        if (self.status is RunStatus.RUNNING) != (self.finished_at is None):
            raise ValueError(f"a {self.status} run cannot have the finish time {self.finished_at}")
        if (self.status is RunStatus.FAILED) != (self.failure is not None):
            raise ValueError(f"a {self.status} run cannot have the failure {self.failure}")

    @classmethod
    def start(cls, source_id: SourceId, at: datetime) -> CollectionRun:
        return cls(CollectionRunId.new(), source_id, at)

    @property
    def must_stop(self) -> bool:
        return self.met_human_check or self._consecutive_failed_reads >= MAX_CONSECUTIVE_FAILED_READS

    @property
    def met_human_check(self) -> bool:
        failure = self.failure or self._last_failed_read
        return failure is not None and failure.kind is FailureKind.HUMAN_CHECK

    @property
    def read_anything(self) -> bool:
        """Whether it asked its source for something, with or without an answer."""
        return self._succeeded_reads > 0 or self.failed_reads > 0

    def read_succeeded(self) -> CollectionRun:
        self._require_running()
        return dataclasses.replace(self, _succeeded_reads=self._succeeded_reads + 1, _consecutive_failed_reads=0)

    def read_failed(self, failure: ConnectorFailure) -> CollectionRun:
        self._require_running()
        return dataclasses.replace(
            self,
            failed_reads=self.failed_reads + 1,
            _consecutive_failed_reads=self._consecutive_failed_reads + (0 if self._just_failed_on(failure.page) else 1),
            _last_failed_read=failure,
        )

    def finish(self, at: datetime) -> CollectionRun:
        """Completed, or failed when the source stopped answering, never answered or asked for a person."""
        self._require_running()
        if self._last_failed_read is not None and (self.must_stop or self._succeeded_reads == 0):
            return self.fail(self._last_failed_read, at)
        return dataclasses.replace(self, status=RunStatus.COMPLETED, finished_at=at)

    def fail(self, failure: ConnectorFailure, at: datetime) -> CollectionRun:
        self._require_running()
        return dataclasses.replace(self, status=RunStatus.FAILED, failure=failure, finished_at=at)

    def _just_failed_on(self, page: str | None) -> bool:
        """The same page failing again says nothing new about whether the source stopped answering."""
        if page is None or self._consecutive_failed_reads == 0 or self._last_failed_read is None:
            return False
        return self._last_failed_read.page == page

    def _require_running(self) -> None:
        if self.status is not RunStatus.RUNNING:
            raise ValueError(f"run {self.run_id.value} is already {self.status}")
