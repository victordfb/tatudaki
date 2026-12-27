from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId, RunStatus
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import in_business_time_zone


class HealthReason(StrEnum):
    NO_RESULTS = "no_results"
    RUN_FAILED = "run_failed"
    HUMAN_CHECK = "human_check"


@dataclass(frozen=True, slots=True)
class SourceHealth:
    """Whether a source's data can be trusted, decided at the end of each of its runs (B5)."""

    source_id: SourceId
    health: ConnectorHealth
    reason: HealthReason | None  # None: healthy
    offers_are_stale: bool
    since: datetime
    checked_at: datetime
    last_run_id: CollectionRunId
    last_run_results: int  # snapshots stored in the run, suspect ones included
    last_healthy_at: datetime | None = None  # None: never healthy
    last_healthy_results: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "since", in_business_time_zone(self.since))
        object.__setattr__(self, "checked_at", in_business_time_zone(self.checked_at))
        if self.last_healthy_at is not None:
            object.__setattr__(self, "last_healthy_at", in_business_time_zone(self.last_healthy_at))
        if (self.health is ConnectorHealth.HEALTHY) != (self.reason is None):
            raise ValueError(f"a {self.health} source cannot have the reason {self.reason}")
        if self.health is not ConnectorHealth.BLOCKED and self.offers_are_stale != (
            self.health is ConnectorHealth.FAILING
        ):
            raise ValueError(f"the offers of a {self.health} source cannot have stale = {self.offers_are_stale}")
        if (self.last_healthy_at is None) != (self.last_healthy_results is None):
            raise ValueError("the time and the results of the last healthy run come together")
        if self.last_run_results < 0 or (self.last_healthy_results or 0) < 0:
            raise ValueError("a run cannot have a negative number of results")

    @classmethod
    def after(cls, run: CollectionRun, results: int, previous: SourceHealth | None) -> SourceHealth | None:
        """The health once `run` finished; a run that asked its source for nothing changes nothing."""
        if run.finished_at is None:
            raise ValueError(f"run {run.run_id.value} has not finished")
        if previous is not None and previous.source_id != run.source_id:
            raise ValueError(f"the previous health belongs to {previous.source_id.value}")
        if run.status is RunStatus.COMPLETED and not run.read_anything:
            return previous

        health, reason = _judge(run, results, previous)
        last_healthy_at, last_healthy_results = (
            (previous.last_healthy_at, previous.last_healthy_results) if previous is not None else (None, None)
        )
        if health is ConnectorHealth.HEALTHY:
            last_healthy_at, last_healthy_results = run.finished_at, results
        return cls(
            source_id=run.source_id,
            health=health,
            reason=reason,
            offers_are_stale=health is ConnectorHealth.FAILING
            # A human check does not show that data already refused is right again.
            or (health is ConnectorHealth.BLOCKED and previous is not None and previous.offers_are_stale),
            since=previous.since if previous is not None and previous.health is health else run.finished_at,
            checked_at=run.finished_at,
            last_run_id=run.run_id,
            last_run_results=results,
            last_healthy_at=last_healthy_at,
            last_healthy_results=last_healthy_results,
        )


def _judge(
    run: CollectionRun, results: int, previous: SourceHealth | None
) -> tuple[ConnectorHealth, HealthReason | None]:
    if run.met_human_check:
        return ConnectorHealth.BLOCKED, HealthReason.HUMAN_CHECK
    if results > 0:
        return ConnectorHealth.HEALTHY, None
    if run.status is RunStatus.FAILED:
        return ConnectorHealth.FAILING, HealthReason.RUN_FAILED
    if previous is not None and previous.last_healthy_results:
        return ConnectorHealth.FAILING, HealthReason.NO_RESULTS
    return ConnectorHealth.HEALTHY, None
