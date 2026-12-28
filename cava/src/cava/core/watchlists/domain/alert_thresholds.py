from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class AlertThresholds:
    list_cheaper_percent: Decimal = Decimal(3)
    low_window_days: int = 90
    low_min_history_days: int = 14

    @property
    def low_window(self) -> timedelta:
        return timedelta(days=self.low_window_days)

    @property
    def low_min_history(self) -> timedelta:
        return timedelta(days=self.low_min_history_days)


DEFAULT_THRESHOLDS = AlertThresholds()

HISTORY_END_MARGIN = timedelta(microseconds=1)  # the history window is open at its end; prices seen now count
