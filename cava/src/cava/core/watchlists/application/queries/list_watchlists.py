from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives, Money and datetimes only.


@dataclass(frozen=True, slots=True)
class WatchlistItemView:
    product_id: UUID
    name: str
    target_price: Money | None
    best_price: Money | None  # None: no fresh price now
    best_source: str | None
    best_seen_at: datetime | None  # aware, America/Sao_Paulo
    low_90_days: Money | None  # None: no price in the last 90 days
    history_days: int  # whole days from the oldest price of the last 90 days to now
    below_target: bool


@dataclass(frozen=True, slots=True)
class SavedListView:
    shopping_list_id: UUID
    name: str
    reference_total: Money | None
    reference_kind: str | None  # "first_plan" | "alerted"; None: no reference yet
    latest_total: Money | None  # the real total of the newest complete plan
    percent_below_reference: Decimal | None  # one decimal; negative when above; None: nothing to compare


@dataclass(frozen=True, slots=True)
class WatchlistsView:
    items: tuple[WatchlistItemView, ...]  # added first
    saved_lists: tuple[SavedListView, ...]  # newest first


@dataclass(frozen=True, slots=True)
class ListWatchlists(Query[WatchlistsView, Never]):
    """The watched items and the saved lists, each with what the alerts compare."""
