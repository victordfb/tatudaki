from enum import StrEnum


class CouponUseOutcome(StrEnum):
    """What a recorded purchase did to one coupon it used (BR-DSC-4)."""

    VERIFIED = "verified"
    ALREADY_VERIFIED_LATER = "already_verified_later"
    SUPERSEDED = "superseded"  # a failure was noted after the purchase: an older purchase does not undo it
    EXPIRED_BEFORE_USE = "expired_before_use"
    UNKNOWN_COUPON = "unknown_coupon"  # nothing stored for that source, seller and code; the person can add it
    FAILED = "failed"  # Discounts could not be reached; recording the purchase again retries it
