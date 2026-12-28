from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from cava.core.purchasing.domain.purchase import Purchase

LIMIT_WINDOW = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class PerCpfLimitWarning:
    """The listing has a per-customer limit and a purchase of the last 30 days already bought it (Q51 D12)."""

    offer_id: str
    limit: int
    units_bought: int
    latest_purchase_on: date


def limit_warnings(
    offer_ids: Collection[str], limits: Mapping[str, int], purchases: Sequence[Purchase], at: datetime
) -> tuple[PerCpfLimitWarning, ...]:
    """One warning per limited offer that a purchase placed in the 30 days up to `at`, inclusive, already contains.

    Offers without a limit give none. It never blocks anything; the units are information (A6.1, A6.3).
    """
    since = at - LIMIT_WINDOW
    recent = [purchase for purchase in purchases if since <= purchase.placed_at <= at]
    warnings: list[PerCpfLimitWarning] = []
    for offer_id in sorted(offer_ids):
        limit = limits.get(offer_id)
        if limit is None:
            continue
        bought = [
            (purchase, item.quantity) for purchase in recent for item in purchase.items if item.offer_id == offer_id
        ]
        if not bought:
            continue
        latest = max(purchase.placed_at for purchase, _ in bought)
        warnings.append(
            PerCpfLimitWarning(offer_id, limit, sum(units for _, units in bought), latest.astimezone(at.tzinfo).date())
        )
    return tuple(warnings)
