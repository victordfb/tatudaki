from dataclasses import dataclass
from typing import Never

from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class RunMonitoringNow(Command[MonitoringRunView, Never]):
    """A person asks for a run; it goes through the same gate, so it is skipped when another run is going."""
