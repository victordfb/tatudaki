import logging
import threading

from cava.core.monitoring.application.commands.tick_schedule import TickSchedule
from cava.core.monitoring.application.ports.scheduler import Waiter
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator

_logger = logging.getLogger(__name__)

TICK_INTERVAL_SECONDS = 30.0
_JOIN_SECONDS = 10.0


class InAppScheduler:
    """Ticks the schedule from a thread of its own while the app is open (D13); no Qt, no timers of the UI."""

    def __init__(
        self, mediator: Mediator, clock: Clock, waiter: Waiter, tick_interval: float = TICK_INTERVAL_SECONDS
    ) -> None:
        self._mediator = mediator
        self._clock = clock
        self._waiter = waiter
        self._tick_interval = tick_interval
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._tick(TickSchedule(starting=True))  # decided before the loop starts: a catch-up never waits a tick
        self._thread = threading.Thread(target=self._loop, name="monitoring-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._waiter.stop()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(_JOIN_SECONDS)

    def _loop(self) -> None:
        while not self._waiter.wait(self._tick_interval):
            self._tick(TickSchedule())

    def _tick(self, request: TickSchedule) -> None:
        try:
            self._mediator.send(request)
        except Exception:
            _logger.exception("The schedule tick at %s failed", self._clock.now().isoformat())
