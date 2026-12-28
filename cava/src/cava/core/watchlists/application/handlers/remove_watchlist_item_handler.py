import logging

from cava.core.shared_kernel.result import Err, Ok, Result
from cava.core.watchlists.application.commands.remove_watchlist_item import (
    NotOnWatchlist,
    RemoveWatchlistItem,
    WatchlistItemRemoved,
)
from cava.core.watchlists.application.ports.alert_gateway import AlertGateway
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.domain.alert_kinds import ITEM_ALERT_KINDS

_logger = logging.getLogger(__name__)


class RemoveWatchlistItemHandler:
    def __init__(self, items: WatchlistRepository, alerts: AlertGateway) -> None:
        self._items = items
        self._alerts = alerts

    def handle(self, request: RemoveWatchlistItem) -> Result[WatchlistItemRemoved, NotOnWatchlist]:
        if not self._items.remove(request.product_id):
            return Err(NotOnWatchlist(request.product_id))
        cleared = 0
        for alert_type in ITEM_ALERT_KINDS:
            try:
                cleared += self._alerts.clear_alert(alert_type, str(request.product_id))
            except Exception:
                _logger.exception("Could not clear the %s alert of the product %s", alert_type, request.product_id)
        return Ok(WatchlistItemRemoved(request.product_id, cleared))
