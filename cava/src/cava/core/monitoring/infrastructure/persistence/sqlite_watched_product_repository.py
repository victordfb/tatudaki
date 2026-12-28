from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.persistence.tables import watched_products
from cava.core.shared_kernel.stored_values import instant_to_text, text_to_instant


class SqliteWatchedProductRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def watch(self, product: WatchedProduct) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                sqlite_insert(watched_products)
                .values(product_id=str(product.product_id), watched_since=instant_to_text(product.watched_since))
                .on_conflict_do_nothing(index_elements=[watched_products.c.product_id])
            )

    def list_all(self) -> tuple[WatchedProduct, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(watched_products).order_by(watched_products.c.watched_since, watched_products.c.product_id)
            )
            return tuple(WatchedProduct(UUID(row.product_id), text_to_instant(row.watched_since)) for row in rows)
