from collections.abc import Collection
from typing import Protocol


class OfferLimits(Protocol):
    def per_customer_limits(self, offer_ids: Collection[str]) -> dict[str, int]:
        """The per-customer limit of each offer that has one; an offer without a limit, or that is not a collected
        listing, is left out."""
        ...
