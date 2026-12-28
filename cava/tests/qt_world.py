import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

from cava.core.shared_kernel.messaging import Request
from cava.core.shared_kernel.result import Ok, Result
from cava.desktop.runtime import DesktopRuntime
from tests.desktop_world import FakeMediator, a_clock

WAIT_SECONDS = 5.0


class FakeScheduler:
    def __init__(self, fail_on_start: bool = False) -> None:
        self.starts = 0
        self.stops = 0
        self._fail_on_start = fail_on_start

    def start(self) -> None:
        self.starts += 1
        if self._fail_on_start:
            raise RuntimeError("the scheduler cannot start")

    def stop(self) -> None:
        self.stops += 1


def a_runtime(
    mediator: Any = None,
    scheduler: Any = None,
    settings_problems: tuple[str, ...] = (),
    planning_enabled: bool = True,
    browser_launcher: Any = None,
) -> DesktopRuntime:
    return DesktopRuntime(
        mediator=FakeMediator() if mediator is None else mediator,
        scheduler=FakeScheduler() if scheduler is None else scheduler,
        clock=a_clock(),
        operator="victor",
        data_directory=Path("data"),
        settings_problems=settings_problems,
        planning_enabled=planning_enabled,
        browser_launcher=browser_launcher,
    )


def pump(application: QApplication, until: Callable[[], bool], seconds: float = WAIT_SECONDS) -> bool:
    """Runs the Qt event queue (queued signals included) until `until` holds; False on timeout."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        application.processEvents()
        if until():
            return True
        time.sleep(0.005)
    application.processEvents()
    return until()


class ControlledWaiter:
    """A scheduler waiter that sleeps until the test releases a tick or stops it; never uses real time."""

    def __init__(self) -> None:
        self._tick = threading.Semaphore(0)
        self._stopped = threading.Event()
        self.asked = 0

    def wait(self, seconds: float) -> bool:
        self.asked += 1
        while not self._stopped.is_set():
            if self._tick.acquire(timeout=0.01):
                return False
        return True

    def release_tick(self) -> None:
        self._tick.release()

    def stop(self) -> None:
        self._stopped.set()


class TickRecordingMediator:
    """Records requests from any thread and lets the test wait until a given number has arrived."""

    def __init__(self) -> None:
        self.sent: list[Request[Any, Any]] = []
        self._lock = threading.Lock()
        self._arrived = threading.Condition(self._lock)

    def send[R, E](self, request: Request[R, E]) -> Result[R, E]:
        with self._arrived:
            self.sent.append(request)
            self._arrived.notify_all()
        return Ok(None)  # type: ignore[arg-type]

    def wait_for(self, count: int, seconds: float = WAIT_SECONDS) -> bool:
        with self._arrived:
            return self._arrived.wait_for(lambda: len(self.sent) >= count, timeout=seconds)
