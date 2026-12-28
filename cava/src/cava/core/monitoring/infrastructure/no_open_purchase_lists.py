from uuid import UUID


class NoOpenPurchaseLists:
    """The seam of the purchase lists (#33): there are none yet."""

    def product_ids(self) -> tuple[UUID, ...]:
        return ()
