from pathlib import Path
from typing import Protocol


class InstanceLock(Protocol):
    def release(self) -> None: ...


class InstanceLockAcquirer(Protocol):
    def __call__(self, lock_file: Path, quiet: bool) -> InstanceLock | None:
        """The lock, or None when another Cava runs (the person was told unless `quiet`)."""
        ...
