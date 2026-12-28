from collections.abc import Mapping

from cava.core.planning.domain.source_shipping import (
    ACTUALS_WINDOW,
    ShippingActual,
    SourceShippingEstimate,
    adjusted_estimate,
)
from cava.core.purchasing.application.ports.shipping_actuals import ShippingActuals


class RecordedShippingEstimates:
    """Corrects the shipping estimate table with what recorded purchases really paid and waited (Q51 D13).

    The settings file is never rewritten; a source without an estimate stays without one.
    """

    def __init__(self, actuals: ShippingActuals) -> None:
        self._actuals = actuals

    def adjusted(self, estimates: Mapping[str, SourceShippingEstimate]) -> dict[str, SourceShippingEstimate]:
        return {
            source: adjusted_estimate(
                estimate,
                [
                    ShippingActual(recorded.shipping_paid, recorded.arrival_business_days)
                    for recorded in self._actuals.recent(source, ACTUALS_WINDOW)
                ],
            )
            for source, estimate in estimates.items()
        }
