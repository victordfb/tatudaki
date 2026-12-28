from collections.abc import Callable


class Observable:
    """What a view model offers a widget: listeners called after every change of state, on the UI thread."""

    def __init__(self) -> None:
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _notify(self) -> None:
        for listener in self._listeners:
            listener()
