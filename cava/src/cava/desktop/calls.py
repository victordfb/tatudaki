import logging

from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered, Request
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.messages import describe_error

_logger = logging.getLogger("cava.desktop")


class CallFailed(Exception):  # noqa: N818 - a signal inside the presentation layer
    def __init__(self, message: str, error: object = None) -> None:
        super().__init__(message)
        self.message = message
        self.error = error


def call[R, E](mediator: Mediator, request: Request[R, E]) -> R:
    """The value of a request; an error becomes a `CallFailed` with its pt-BR text, and a missing handler is logged."""
    match mediator.send(request):
        case Ok(value):
            return value
        case Err(error):
            if isinstance(error, NoHandlerRegistered):
                _logger.error("%s", error.message)
            else:
                _logger.info("%s failed: %s", type(request).__name__, getattr(error, "message", error))
            raise CallFailed(describe_error(error), error)


def log_unexpected(what: str) -> None:
    _logger.exception("Unexpected error while %s", what)
