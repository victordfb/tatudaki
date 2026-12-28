from typing import Protocol


class Scheduler(Protocol):
    def start(self) -> None:
        """Catches up when the last run is old, then keeps the schedule until `stop`."""
        ...

    def stop(self) -> None: ...


class Waiter(Protocol):
    def wait(self, seconds: float) -> bool:
        """Waits up to `seconds`; True when `stop` ended the wait."""
        ...

    def stop(self) -> None: ...
