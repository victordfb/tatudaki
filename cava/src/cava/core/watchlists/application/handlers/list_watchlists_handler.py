from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Never
from uuid import UUID

from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Ok, Result
from cava.core.watchlists.application.ports.best_prices import BestPrice, BestPrices
from cava.core.watchlists.application.ports.list_reference_repository import ListReferenceRepository
from cava.core.watchlists.application.ports.price_history import PriceHistory
from cava.core.watchlists.application.ports.product_names import ProductNames
from cava.core.watchlists.application.ports.saved_list_plans import SavedListPlans, SavedLists
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.application.queries.list_watchlists import (
    ListWatchlists,
    SavedListView,
    WatchlistItemView,
    WatchlistsView,
)
from cava.core.watchlists.domain.alert_thresholds import DEFAULT_THRESHOLDS, HISTORY_END_MARGIN, AlertThresholds
from cava.core.watchlists.domain.alert_titles import rounded_percent
from cava.core.watchlists.domain.price_rules import HistoryPoint, below_target
from cava.core.watchlists.domain.watchlist_item import WatchlistItem


class ListWatchlistsHandler:
    def __init__(
        self,
        items: WatchlistRepository,
        references: ListReferenceRepository,
        saved_lists: SavedLists,
        plans: SavedListPlans,
        best_prices: BestPrices,
        price_history: PriceHistory,
        product_names: ProductNames,
        clock: Clock,
        thresholds: AlertThresholds = DEFAULT_THRESHOLDS,
    ) -> None:
        self._items = items
        self._references = references
        self._saved_lists = saved_lists
        self._plans = plans
        self._best_prices = best_prices
        self._price_history = price_history
        self._product_names = product_names
        self._clock = clock
        self._thresholds = thresholds

    def handle(self, request: ListWatchlists) -> Result[WatchlistsView, Never]:
        return Ok(WatchlistsView(self._item_views(), self._saved_list_views()))

    def _item_views(self) -> tuple[WatchlistItemView, ...]:
        items = self._items.list_all()
        if not items:
            return ()
        now = self._clock.now()
        product_ids = frozenset(item.product_id for item in items)
        best = self._best_prices.best_for(product_ids, now)
        history = self._price_history.points(product_ids, now - self._thresholds.low_window, now + HISTORY_END_MARGIN)
        names = self._product_names.names_of(product_ids)
        return tuple(_item_view(item, names, best, history, now) for item in items)

    def _saved_list_views(self) -> tuple[SavedListView, ...]:
        references = {reference.shopping_list_id: reference for reference in self._references.list_all()}
        views = []
        for saved in self._saved_lists.saved_lists():
            reference = references.get(saved.shopping_list_id)
            latest = next((p for p in self._plans.plans_of(saved.shopping_list_id) if p.is_complete), None)
            latest_total = None if latest is None else latest.real_total
            percent: Decimal | None = None
            if reference is not None and latest_total is not None and reference.total.is_positive():
                gap = (reference.total - latest_total).amount * 100 / reference.total.amount
                percent = rounded_percent(gap)
            views.append(
                SavedListView(
                    saved.shopping_list_id,
                    saved.name,
                    None if reference is None else reference.total,
                    None if reference is None else reference.kind.value,
                    latest_total,
                    percent,
                )
            )
        return tuple(views)


def _item_view(
    item: WatchlistItem,
    names: Mapping[UUID, str],
    best: Mapping[UUID, BestPrice],
    history: Mapping[UUID, tuple[HistoryPoint, ...]],
    now: datetime,
) -> WatchlistItemView:
    offer = best.get(item.product_id)
    points = history.get(item.product_id, ())
    return WatchlistItemView(
        product_id=item.product_id,
        name=names.get(item.product_id, str(item.product_id)),
        target_price=item.target_price,
        best_price=None if offer is None else offer.price,
        best_source=None if offer is None else offer.source,
        best_seen_at=None if offer is None else offer.seen_at,
        low_90_days=min((point.price for point in points), default=None),
        history_days=0 if not points else (now - min(point.seen_at for point in points)).days,
        below_target=offer is not None and below_target(offer.price, item.target_price),
    )
