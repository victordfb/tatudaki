from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from cava.core.discounts.application.commands.add_coupon import (
    AddCoupon,
    CouponAlreadyExists,
    InvalidCoupon,
)
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    CouponCode,
    CouponId,
    CouponProvenance,
    CouponVerificationState,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon_event import CouponEventKind
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def an_add_command(**terms: Any) -> AddCoupon:
    defaults: dict[str, Any] = {
        "source": "Kabum",
        "code": "tatu10",
        "percent": Decimal("10"),
        "recorded_by": "victor",
    }
    return AddCoupon(**(defaults | terms))


def stored_id(result: Any) -> UUID:
    assert isinstance(result, Ok)
    assert isinstance(result.value, UUID)
    return result.value


def test_adding_a_coupon_returns_its_id_and_stores_it_unverified_and_manual(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    result = AddCouponHandler(repository, clock).handle(an_add_command())

    coupon = repository.get(CouponId(stored_id(result)))
    assert coupon is not None
    assert coupon.code == CouponCode("TATU10")
    assert coupon.code.value == "TATU10"
    assert coupon.source == "Kabum"
    assert coupon.seller is None
    assert coupon.provenance is CouponProvenance.MANUAL
    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert coupon.verified_at is None
    assert coupon.discount == PercentDiscount(Decimal("10"))
    assert coupon.added_at == NOW


def test_the_first_history_event_says_who_and_when(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = stored_id(AddCouponHandler(repository, clock).handle(an_add_command()))

    [event] = repository.events_of([CouponId(coupon_id)])[CouponId(coupon_id)]
    assert event.kind is CouponEventKind.ADDED
    assert event.by == "victor"
    assert event.at == NOW


def test_the_command_has_no_provenance_argument() -> None:
    with pytest.raises(TypeError):
        AddCoupon(source="Kabum", code="A", recorded_by="v", percent=Decimal(5), provenance="account")  # type: ignore[call-arg]


def test_a_coupon_with_every_term_is_stored_as_given(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    command = an_add_command(
        discount_kind="percent",
        cap=Decimal("200.00"),
        seller="Loja A",
        minimum_amount=Decimal("1000.00"),
        minimum_base="whole_order",
        eligible_product_ids=frozenset({"ryzen", "fan"}),
        eligibility_known=False,
        stackable=True,
        multi_use=True,
        expires_on=date(2026, 12, 31),
        cashback_provider="Méliuz",
    )

    coupon = repository.get(CouponId(stored_id(AddCouponHandler(repository, clock).handle(command))))

    assert coupon is not None
    assert coupon.discount == PercentDiscount(Decimal("10"), Money.of("200.00"))
    assert coupon.seller == "Loja A"
    assert coupon.minimum is not None
    assert coupon.minimum.amount == Money.of("1000.00")
    assert coupon.minimum.base is MinimumBase.WHOLE_ORDER
    assert coupon.eligible_product_ids == frozenset({"ryzen", "fan"})
    assert coupon.eligibility_known is False
    assert coupon.stackable is True
    assert coupon.multi_use is True
    assert coupon.cashback_provider == "Méliuz"


def test_the_expiry_day_lasts_until_the_last_microsecond_in_the_business_time_zone(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    command = an_add_command(expires_on=date(2026, 12, 31))

    coupon = repository.get(CouponId(stored_id(AddCouponHandler(repository, clock).handle(command))))

    assert coupon is not None
    last = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    assert coupon.expires_at == last
    assert coupon.expires_at is not None
    assert coupon.expires_at.utcoffset() == last.utcoffset()
    assert not coupon.is_expired_at(last)
    assert coupon.is_expired_at(last + timedelta(microseconds=1))


def test_a_fixed_amount_coupon_and_a_free_shipping_coupon(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)

    fixed = repository.get(
        CouponId(stored_id(handler.handle(an_add_command(code="F", percent=None, amount=Decimal("50.00")))))
    )
    free = repository.get(
        CouponId(stored_id(handler.handle(an_add_command(code="S", percent=None, discount_kind="free_shipping"))))
    )

    assert fixed is not None
    assert free is not None
    assert fixed.discount == AmountDiscount(Money.of("50.00"))
    assert free.discount == FreeShippingDiscount()


def test_a_free_shipping_coupon_may_have_a_minimum(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    command = an_add_command(
        percent=None,
        discount_kind="free_shipping",
        minimum_amount=Decimal("1000.00"),
        minimum_base="eligible_items",
    )

    result = AddCouponHandler(repository, clock).handle(command)

    assert isinstance(result, Ok)


@pytest.mark.parametrize(
    "terms",
    [
        {"percent": Decimal("0")},
        {"percent": Decimal("100")},
        {"percent": Decimal("-5")},
        {"cap": Decimal("0.00")},
        {"cap": Decimal("-10.00")},
        {"percent": None, "amount": Decimal("0.00")},
        {"percent": None, "amount": Decimal("-1.00")},
        {"minimum_amount": Decimal("0.00"), "minimum_base": "whole_order"},
        {"minimum_amount": Decimal("-1.00"), "minimum_base": "whole_order"},
        {"minimum_amount": Decimal("100.00")},
        {"minimum_base": "whole_order"},
        {"eligible_product_ids": frozenset()},
        {"cashback_provider": "   "},
        {"code": ""},
        {"code": "   "},
        {"code": "TA TU"},
        {"source": " "},
        {"seller": " "},
        {"percent": Decimal("10"), "amount": Decimal("5.00")},
        {"percent": None, "amount": None},
        {"discount_kind": "amount"},
        {"discount_kind": "percent", "percent": None},
        {"discount_kind": "free_shipping", "percent": Decimal("10")},
        {"percent": None, "amount": Decimal("10.00"), "cap": Decimal("5.00")},
        {"cap": Decimal("1.234")},
    ],
)
def test_invalid_terms_are_refused_with_a_reason_and_store_nothing(
    terms: dict[str, Any], clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    result = AddCouponHandler(repository, clock).handle(an_add_command(**terms))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCoupon)
    assert result.error.reason
    assert repository.list_all() == ()


@pytest.mark.parametrize("recorded_by", ["", "   ", "\t"])
def test_a_blank_recorded_by_is_refused(
    recorded_by: str, clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    result = AddCouponHandler(repository, clock).handle(an_add_command(recorded_by=recorded_by))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCoupon)
    assert repository.list_all() == ()


def test_the_same_source_seller_and_code_is_refused_while_the_first_is_current(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)
    first = stored_id(handler.handle(an_add_command(expires_on=date(2026, 12, 31))))

    again = handler.handle(an_add_command(code=" Tatu10 ", percent=Decimal("15"), expires_on=date(2027, 1, 31)))

    assert again == Err(CouponAlreadyExists(first))
    assert len(repository.list_all()) == 1
    assert len(repository.events_of([CouponId(first)])[CouponId(first)]) == 1


def test_a_duplicate_is_refused_whatever_the_verification_of_the_first(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)
    first = stored_id(handler.handle(an_add_command()))
    coupon = repository.get(CouponId(first))
    assert coupon is not None
    failed, event = coupon.mark_failed("victor", NOW)
    repository.save(failed, event)

    again = handler.handle(an_add_command())

    assert again == Err(CouponAlreadyExists(first))


def test_a_duplicate_ignores_the_seller_and_source_differences(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)
    handler.handle(an_add_command())

    assert isinstance(handler.handle(an_add_command(source="Pichau")), Ok)
    assert isinstance(handler.handle(an_add_command(seller="Loja A")), Ok)
    assert isinstance(handler.handle(an_add_command(seller="Loja B")), Ok)
    assert len(repository.list_all()) == 4


def test_the_same_code_is_accepted_after_the_first_one_expired(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)
    first = stored_id(handler.handle(an_add_command(expires_on=date(2026, 12, 21))))
    clock.set(datetime(2026, 12, 22, 9, 0, tzinfo=BUSINESS_TIME_ZONE))

    second = stored_id(handler.handle(an_add_command()))

    assert second != first
    assert len(repository.list_all()) == 2
    assert repository.get(CouponId(first)) is not None


def test_a_duplicate_on_the_last_instant_of_the_expiry_day_is_still_refused(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    handler = AddCouponHandler(repository, clock)
    first = stored_id(handler.handle(an_add_command(expires_on=date(2026, 12, 21))))
    clock.set(datetime(2026, 12, 21, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE))

    assert handler.handle(an_add_command()) == Err(CouponAlreadyExists(first))
