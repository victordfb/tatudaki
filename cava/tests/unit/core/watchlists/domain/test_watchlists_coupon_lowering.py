from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.coupon_lowering import CouponKey, coupons_lowering

PROMO = CouponKey.of("Kabum", "PROMO10")
OTHER = CouponKey.of("Pichau", "FRETE")


def test_the_key_folds_the_source_and_upper_cases_the_code() -> None:
    key = CouponKey.of("  Mercado Livre ", " promo10 ")

    assert key == CouponKey("mercado livre", "PROMO10")
    assert CouponKey.of("KABUM", "promo10") == CouponKey.of("kabum", "PROMO10")


def test_a_verified_and_applied_coupon_with_a_lower_total_lowers_the_list() -> None:
    lowering = coupons_lowering(Money.of("10000.00"), Money.of("9200.00"), [PROMO], [PROMO])

    assert lowering == (PROMO,)


def test_a_total_that_is_not_lower_lowers_nothing() -> None:
    assert coupons_lowering(Money.of("9200.00"), Money.of("9200.00"), [PROMO], [PROMO]) == ()
    assert coupons_lowering(Money.of("9200.00"), Money.of("9300.00"), [PROMO], [PROMO]) == ()


def test_a_coupon_that_was_not_applied_or_not_verified_lowers_nothing() -> None:
    assert coupons_lowering(Money.of("10.00"), Money.of("9.00"), [], [PROMO]) == ()
    assert coupons_lowering(Money.of("10.00"), Money.of("9.00"), [PROMO], []) == ()
    assert coupons_lowering(Money.of("10.00"), Money.of("9.00"), [PROMO], [OTHER]) == ()


def test_the_same_code_at_another_source_is_another_coupon() -> None:
    assert coupons_lowering(Money.of("10.00"), Money.of("9.00"), [CouponKey.of("Pichau", "PROMO10")], [PROMO]) == ()


def test_each_coupon_appears_once_in_a_stable_order() -> None:
    lowering = coupons_lowering(Money.of("10.00"), Money.of("9.00"), [PROMO, OTHER, PROMO], iter([OTHER, PROMO, PROMO]))

    assert lowering == tuple(sorted({PROMO, OTHER}))
