from dataclasses import dataclass
from typing import Any, Protocol

from cava.core.shared_kernel.result import Result


class Request[R, E]:
    """Marker base for messages sent through the `Mediator`.

    R is the success value type and E the business error type of the handler's `Result`.
    Subclasses are frozen dataclasses; one handler class handles exactly one request type.
    """


class Command[R, E](Request[R, E]):
    pass


class Query[R, E](Request[R, E]):
    pass


@dataclass(frozen=True, slots=True)
class NoHandlerRegistered:
    request_type: type[Any]

    @property
    def message(self) -> str:
        return f"No handler registered for {self.request_type.__qualname__}"


class RequestHandler[Q: Request[Any, Any], R, E](Protocol):
    def handle(self, request: Q) -> Result[R, E]: ...


class Mediator(Protocol):
    def send[R, E](self, request: Request[R, E]) -> Result[R, E | NoHandlerRegistered]: ...
