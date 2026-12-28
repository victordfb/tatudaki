from typing import Protocol
from uuid import UUID


class RunLauncher(Protocol):
    def launch(self, run_id: UUID) -> None:
        """Returns at once; the work of the run happens elsewhere."""
        ...
