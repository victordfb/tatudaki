from collections.abc import Mapping
from typing import Protocol

from cava.core.planning.domain.source_shipping import SourceShippingEstimate


class ShippingEstimateAdjuster(Protocol):
    def adjusted(self, estimates: Mapping[str, SourceShippingEstimate]) -> dict[str, SourceShippingEstimate]:
        """The estimates of the settings file corrected by what recorded purchases really paid and waited; a source
        without an estimate stays without one."""
        ...
