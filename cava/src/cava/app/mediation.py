from typing import Any, cast

import mediatr

from cava.core.shared_kernel.messaging import NoHandlerRegistered, Request, RequestHandler
from cava.core.shared_kernel.result import Err, Result


class DuplicateHandlerRegistration(Exception):  # noqa: N818 - name fixed by the shared contract
    def __init__(self, request_type: type[Any]) -> None:
        super().__init__(f"A handler is already registered for {request_type.__qualname__}")
        self.request_type = request_type


class MediatrMediator:
    """`Mediator` port adapter over mediatr, the only module allowed to import it.

    mediatr keeps a process-global, first-wins registry keyed by request type and discovers the request type
    from the `handle` annotation. This adapter bypasses both: it keeps its own registrations, writes the
    request type -> handler class entry into mediatr's registry explicitly, and lets mediatr instantiate
    handlers through `_resolve_handler`, which returns the registered instance (so handlers can take
    constructor dependencies).
    """

    def __init__(self) -> None:
        self._handler_by_request_type: dict[type[Any], RequestHandler[Any, Any, Any]] = {}
        self._handler_by_class: dict[type[Any], RequestHandler[Any, Any, Any]] = {}
        self._mediatr = mediatr.Mediator(handler_class_manager=self._resolve_handler)

    def register[Q: Request[Any, Any]](self, request_type: type[Q], handler: RequestHandler[Q, Any, Any]) -> None:
        handler_class = type(handler)
        if request_type in self._handler_by_request_type or handler_class in self._handler_by_class:
            raise DuplicateHandlerRegistration(request_type)
        self._handler_by_request_type[request_type] = handler
        self._handler_by_class[handler_class] = handler
        mediatr.__handlers__[request_type] = handler_class

    def send[R, E](self, request: Request[R, E]) -> Result[R, E | NoHandlerRegistered]:
        request_type = type(request)
        handler = self._handler_by_request_type.get(request_type)
        if handler is None:
            return Err(NoHandlerRegistered(request_type))
        # Re-assert this instance's entry: another instance may have overwritten the shared global registry.
        mediatr.__handlers__[request_type] = type(handler)
        try:
            response = self._mediatr.send(request)
        except mediatr.HandlerNotFoundError:
            return Err(NoHandlerRegistered(request_type))
        return cast(Result[R, E | NoHandlerRegistered], response)

    def _resolve_handler(self, handler_class: type[Any], is_behavior: bool = False) -> Any:
        return self._handler_by_class[handler_class]
