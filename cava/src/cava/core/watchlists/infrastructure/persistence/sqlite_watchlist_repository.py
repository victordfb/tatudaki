from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Row, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_optional_money,
)
from cava.core.watchlists.domain.watchlist_item import WatchlistItem
from cava.core.watchlists.infrastructure.persistence.tables import watchlist_items


class SqliteWatchlistRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, item: WatchlistItem) -> bool:
        try:
            with self._engine.begin() as connection:
                connection.execute(
                    insert(watchlist_items).values(
                        product_id=str(item.product_id),
                        target_price=optional_money_to_text(item.target_price),
                        added_at=instant_to_text(item.added_at),
                    )
                )
        except IntegrityError:
            return False
        return True

    def get(self, product_id: UUID) -> WatchlistItem | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(watchlist_items).where(watchlist_items.c.product_id == str(product_id))
            ).one_or_none()
        return None if row is None else _item_of(row)

    def set_target(self, product_id: UUID, target_price: Money | None) -> bool:
        with self._engine.begin() as connection:
            result = connection.execute(
                update(watchlist_items)
                .where(watchlist_items.c.product_id == str(product_id))
                .values(target_price=optional_money_to_text(target_price))
            )
            return result.rowcount > 0

    def remove(self, product_id: UUID) -> bool:
        with self._engine.begin() as connection:
            result = connection.execute(delete(watchlist_items).where(watchlist_items.c.product_id == str(product_id)))
            return result.rowcount > 0

    def list_all(self) -> tuple[WatchlistItem, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(watchlist_items)).all()
        items = [_item_of(row) for row in rows]
        return tuple(sorted(items, key=lambda item: (item.added_at, item.product_id)))


def _item_of(row: Row[Any]) -> WatchlistItem:
    return WatchlistItem(
        product_id=UUID(row.product_id),
        target_price=text_to_optional_money(row.target_price),
        added_at=text_to_instant(row.added_at),
    )
