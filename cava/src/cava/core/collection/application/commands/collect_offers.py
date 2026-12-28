from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never collection-domain types.


@dataclass(frozen=True, slots=True)
class SourceRunOutcome:
    run_id: UUID
    source: str
    status: Literal["completed", "failed"]
    snapshots: int  # suspect ones included
    suspect_snapshots: int
    closed_listings: int
    failed_reads: int
    failure_kind: str | None  # None: the run completed
    failure_detail: str | None
    health: str | None  # of the source after this run: "healthy", "failing" or "blocked"; None: never read


@dataclass(frozen=True, slots=True)
class OffersCollected:
    runs: tuple[SourceRunOutcome, ...]  # one per source, failed ones included


@dataclass(frozen=True, slots=True)
class InvalidCollectionRequest:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid collection request: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class CollectOffers(Command[OffersCollected, InvalidCollectionRequest]):
    """Runs the searches on each source, then refreshes the source's other open listings."""

    searches: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()  # source ids; empty: every registered source
    refresh_listing_ids: tuple[UUID, ...] | None = None  # None: every open listing; else only the open ones listed
    # False for a read made on demand (planning): a failure of it is not recorded against the source's health, so
    # the offers it did not renew stay usable until they are 24 hours old; a human check is still recorded.
    failures_count_as_health: bool = True
