from dataclasses import dataclass
from datetime import datetime
from typing import Never

from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives only, never collection-domain types.


@dataclass(frozen=True, slots=True)
class SourceHealthView:
    source: str
    name: str  # planning names sources by this one
    health: str | None  # "healthy", "failing" or "blocked"; None: never read
    reason: str | None  # "no_results", "run_failed" or "human_check"; None: healthy or never read
    detail: str | None  # why the last run failed, which a healthy source can have too
    offers_are_stale: bool  # True: planning must leave out its offers
    since: datetime | None  # when the current health began; every time is aware, America/Sao_Paulo
    checked_at: datetime | None
    last_run_results: int | None
    last_healthy_at: datetime | None
    last_healthy_results: int | None


@dataclass(frozen=True, slots=True)
class ListSourcesHealth(Query[tuple[SourceHealthView, ...], Never]):
    """Every registered source, in registration order."""
