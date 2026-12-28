from typing import Protocol


class RunGate(Protocol):
    """One run at a time."""

    def try_acquire(self) -> bool:
        """Never waits: False when a run holds the gate."""
        ...

    def release(self) -> None: ...
