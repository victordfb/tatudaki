import inspect
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import Coupon, CouponCode, CouponId, PercentDiscount
from cava.core.discounts.domain.coupon_event import CouponEvent
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.discounts.infrastructure.persistence.sqlite_coupon_repository import SqliteCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
FORBIDDEN = ("delete", "remove", "purge", "drop", "clear", "discard", "pop", "truncate")


def public_methods(cls: type) -> set[str]:
    return {name for name, _ in inspect.getmembers(cls, inspect.isfunction) if not name.startswith("_")}


@pytest.mark.parametrize("cls", [CouponRepository, InMemoryCouponRepository, SqliteCouponRepository])
def test_no_coupon_repository_has_a_method_that_deletes(cls: type) -> None:
    assert [name for name in public_methods(cls) if any(word in name.lower() for word in FORBIDDEN)] == []


def test_the_port_methods_are_exactly_the_planned_ones() -> None:
    assert public_methods(CouponRepository) == {
        "add",
        "get",
        "find_current",
        "save",
        "record_sighting",
        "list_all",
        "events_of",
    }


def a_coupon(code: str) -> tuple[Coupon, CouponEvent]:
    return Coupon.add(
        source="Kabum", code=CouponCode(code), discount=PercentDiscount(Decimal(5)), now=NOW, by="v", seen_at=NOW
    )


def test_the_in_memory_repository_refuses_to_add_twice_or_save_an_unknown_coupon() -> None:
    repository = InMemoryCouponRepository()
    coupon, event = a_coupon("A")
    repository.add(coupon, event)

    with pytest.raises(ValueError, match="already added"):
        repository.add(coupon, event)
    other, other_event = a_coupon("B")
    with pytest.raises(ValueError, match="never added"):
        repository.save(other, other_event)
    assert repository.get(CouponId.new()) is None


def test_the_in_memory_repository_records_a_sighting_without_an_event_and_refuses_an_unknown_coupon() -> None:
    repository = InMemoryCouponRepository()
    coupon, event = a_coupon("A")
    repository.add(coupon, event)
    later = NOW + timedelta(days=1)

    repository.record_sighting(coupon.coupon_id, later)
    repository.record_sighting(coupon.coupon_id, NOW)

    stored = repository.get(coupon.coupon_id)
    assert stored is not None
    assert (stored.first_seen_at, stored.last_seen_at) == (NOW, later)
    assert repository.events_of([coupon.coupon_id]) == {coupon.coupon_id: (event,)}
    with pytest.raises(ValueError, match="never added"):
        repository.record_sighting(CouponId.new(), NOW)
