from datetime import datetime
from uuid import uuid7

import pytest

from cava.core.monitoring.domain.watched_product import WatchedProduct


def test_a_product_cannot_be_watched_since_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="naive"):
        WatchedProduct(uuid7(), datetime(2026, 12, 27, 11, 0))
