from datetime import UTC, datetime, timedelta
from uuid import uuid7

from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.in_memory import InMemoryWatchedProductRepository

NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)


def test_products_are_listed_the_longest_watched_first_and_keep_their_first_date() -> None:
    repository = InMemoryWatchedProductRepository()
    assert repository.list_all() == ()
    oldest_id, tied_id, second_id = uuid7(), uuid7(), uuid7()
    first = WatchedProduct(second_id, NOW)
    tied, late = WatchedProduct(tied_id, NOW), WatchedProduct(oldest_id, NOW + timedelta(hours=1))

    for product in (late, first, tied, WatchedProduct(second_id, NOW - timedelta(days=1))):
        repository.watch(product)

    assert repository.list_all() == (tied, first, late)
