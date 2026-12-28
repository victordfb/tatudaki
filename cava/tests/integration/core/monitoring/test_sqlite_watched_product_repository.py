from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid7

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

NOW = datetime(2026, 12, 27, 8, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def repository(tmp_path: Path) -> SqliteWatchedProductRepository:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return SqliteWatchedProductRepository(engine)


def test_products_are_listed_the_longest_watched_first(repository: SqliteWatchedProductRepository) -> None:
    assert repository.list_all() == ()
    late_id, tied_id, second_id = uuid7(), uuid7(), uuid7()
    late, tied = WatchedProduct(late_id, NOW + timedelta(hours=1)), WatchedProduct(tied_id, NOW)
    second = WatchedProduct(second_id, NOW.astimezone(UTC))

    for product in (late, second, tied):
        repository.watch(product)

    assert repository.list_all() == (tied, second, late)
    assert repository.list_all()[0].watched_since.tzinfo is BUSINESS_TIME_ZONE


@pytest.mark.parametrize("later", [timedelta(days=1), timedelta(days=-1)])
def test_watching_again_keeps_the_first_date(repository: SqliteWatchedProductRepository, later: timedelta) -> None:
    product = WatchedProduct(uuid7(), NOW)
    repository.watch(product)

    repository.watch(WatchedProduct(product.product_id, NOW + later))

    assert repository.list_all() == (product,)
