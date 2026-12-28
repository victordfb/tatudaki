from collections.abc import Callable
from uuid import UUID


class InlineRunLauncher:
    """Runs the work at once, on the calling thread: for tests and for tools that want one run to finish first."""

    def __init__(self, execute: Callable[[UUID], object]) -> None:
        self._execute = execute

    def launch(self, run_id: UUID) -> None:
        self._execute(run_id)


class DeferredRunLauncher:
    """Keeps the runs until `run_all`, which holds a run "in progress" for as long as a test needs."""

    def __init__(self, execute: Callable[[UUID], object]) -> None:
        self._execute = execute
        self.pending: list[UUID] = []

    def launch(self, run_id: UUID) -> None:
        self.pending.append(run_id)

    def run_all(self) -> None:
        pending, self.pending = self.pending, []
        for run_id in pending:
            self._execute(run_id)
