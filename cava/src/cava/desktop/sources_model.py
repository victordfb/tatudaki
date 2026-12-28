from dataclasses import dataclass

from cava.core.collection.application.queries.list_sources_health import SourceHealthView
from cava.desktop.formatting import format_instant
from cava.desktop.messages import (
    HEALTH_SINCE,
    LAST_ERROR,
    LAST_HEALTHY,
    LAST_RUN,
    PRICES_READ_MANY,
    PRICES_READ_ONE,
    STALE_OFFERS,
    health_name,
    health_reason_name,
)


@dataclass(frozen=True, slots=True)
class SourceRowModel:
    source_id: str
    name: str
    health: str | None
    health_text: str
    reason_text: str | None
    last_run_text: str | None
    last_error_text: str | None
    since_text: str | None
    last_healthy_text: str | None
    stale_text: str | None

    @property
    def is_blocked(self) -> bool:
        return self.health == "blocked"


def build_source_rows(views: tuple[SourceHealthView, ...]) -> tuple[SourceRowModel, ...]:
    return tuple(_row(view) for view in views)


def prices_read(count: int) -> str:
    return PRICES_READ_ONE if count == 1 else PRICES_READ_MANY.format(count=count)


def _row(view: SourceHealthView) -> SourceRowModel:
    never_read = view.health is None
    last_run = None
    if not never_read and view.checked_at is not None:
        count = "sem contagem" if view.last_run_results is None else prices_read(view.last_run_results)
        last_run = LAST_RUN.format(when=format_instant(view.checked_at), count=count)
    show_healthy_time = view.health != "healthy" and view.last_healthy_at is not None
    return SourceRowModel(
        source_id=view.source,
        name=view.name,
        health=view.health,
        health_text=health_name(view.health),
        reason_text=None if view.reason is None else health_reason_name(view.reason),
        last_run_text=last_run,
        last_error_text=LAST_ERROR.format(detail=view.detail) if view.detail else None,
        since_text=None if view.since is None else HEALTH_SINCE.format(when=format_instant(view.since)),
        last_healthy_text=(
            LAST_HEALTHY.format(when=format_instant(view.last_healthy_at))
            if show_healthy_time and view.last_healthy_at is not None
            else None
        ),
        stale_text=STALE_OFFERS if view.offers_are_stale else None,
    )
