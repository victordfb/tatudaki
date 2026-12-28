import threading


class ThreadingRunGate:
    """One run at a time, in this process: Cava is a single-user, single-process app (D12)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        return self._lock.acquire(blocking=False)

    def release(self) -> None:
        if self._lock.locked():
            self._lock.release()
