from collections.abc import Collection, Sequence
from datetime import datetime

from cava.core.purchasing.application.commands.record_purchase import LimitWarning
from cava.core.purchasing.application.ports.offer_limits import OfferLimits
from cava.core.purchasing.application.queries.get_purchase_status import AccuracyView
from cava.core.purchasing.domain.limit_warning import PerCpfLimitWarning, limit_warnings
from cava.core.purchasing.domain.purchase import DEFAULT_TARGETS, Accuracy, Purchase


def accuracy_view_of(accuracy: Accuracy) -> AccuracyView:
    shipping = accuracy.shipping_deviation
    return AccuracyView(
        planned=accuracy.planned,
        paid=accuracy.paid,
        deviation_amount=accuracy.deviation.amount,
        deviation_percent=accuracy.deviation.percent,
        planned_shipping=accuracy.planned_shipping,
        shipping_paid=accuracy.shipping_paid,
        shipping_deviation_amount=None if shipping is None else shipping.amount,
        shipping_deviation_percent=None if shipping is None else shipping.percent,
        total_target_percent=DEFAULT_TARGETS.total_percent,
        shipping_target_percent=DEFAULT_TARGETS.shipping_percent,
        total_within_target=accuracy.total_within_target,
        shipping_within_target=accuracy.shipping_within_target,
    )


def warnings_of(
    offer_ids: Collection[str], limits: OfferLimits, purchases: Sequence[Purchase], at: datetime
) -> tuple[LimitWarning, ...]:
    """The per-CPF limit warnings of an order's offers against the purchases of the 30 days up to `at`."""
    known_limits = limits.per_customer_limits(offer_ids)
    if not known_limits:
        return ()
    return tuple(_view_of(warning) for warning in limit_warnings(offer_ids, known_limits, purchases, at))


def _view_of(warning: PerCpfLimitWarning) -> LimitWarning:
    return LimitWarning(
        "per_cpf_limit_already_used",
        warning.offer_id,
        warning.limit,
        warning.units_bought,
        warning.latest_purchase_on,
    )
