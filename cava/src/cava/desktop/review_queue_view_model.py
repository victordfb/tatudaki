from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.identification.application.commands.answer_review_item import (
    AnswerReviewItem,
    ReviewItemClosed,
    ReviewItemNotFound,
    ReviewItemOutdated,
)
from cava.core.identification.application.queries.list_review_items import ListReviewItems, ReviewItemView
from cava.core.shared_kernel.messaging import Mediator
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import UNEXPECTED_ERROR
from cava.desktop.observable import Observable
from cava.desktop.review_queue_model import AnswerOption, ReviewRowModel, build_review_rows

type ReviewState = Literal["idle", "loading", "ready", "answering", "error"]

_REFRESH_AFTER = (ReviewItemOutdated, ReviewItemClosed, ReviewItemNotFound)


@dataclass(frozen=True, slots=True)
class _Loaded:
    items: tuple[ReviewItemView, ...]
    names: dict[str, str] | None


@dataclass(frozen=True, slots=True)
class _Failed:
    message: str


@dataclass(frozen=True, slots=True)
class _Answered:
    message: str
    reload: bool
    refused: bool


class ReviewQueueViewModel(Observable):
    """Screen 5: the open review items and their answers; every request runs off the UI thread."""

    def __init__(self, mediator: Mediator, dispatcher: Dispatcher) -> None:
        super().__init__()
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._generation = 0
        self._carried_message: str | None = None
        self._names: dict[str, str] = {}
        self._items: tuple[ReviewItemView, ...] = ()
        self.rows: tuple[ReviewRowModel, ...] = ()
        self.selected: UUID | None = None
        self.state: ReviewState = "idle"
        self.message: str | None = None

    @property
    def selected_row(self) -> ReviewRowModel | None:
        return next((row for row in self.rows if row.item_id == self.selected), None)

    def refresh(self) -> None:
        self._load(reload_names=True)

    def select(self, item_id: UUID | None) -> None:
        if item_id is not None and all(row.item_id != item_id for row in self.rows):
            return
        self.selected = item_id
        self._notify()

    def answer(self, option: AnswerOption) -> None:
        row = self.selected_row
        if row is None or self.state == "answering":
            return
        self.state = "answering"
        self.message = None
        self._carried_message = None
        self._notify()
        item_id = row.item_id
        self._dispatcher.run_in_background(lambda: self._answer_work(item_id, option), self._answered)

    def _answer_work(self, item_id: UUID, option: AnswerOption) -> _Answered:
        try:
            call(self._mediator, AnswerReviewItem(item_id, option.kind, option.product_id))
        except CallFailed as failed:
            return _Answered(failed.message, isinstance(failed.error, _REFRESH_AFTER), refused=True)
        except Exception:
            log_unexpected("answering a review item")
            return _Answered(UNEXPECTED_ERROR, reload=False, refused=True)
        return _Answered(option.done_text, reload=True, refused=False)

    def _answered(self, outcome: _Answered) -> None:
        if outcome.reload:
            self._carried_message = outcome.message
            self._load(reload_names=False, message=outcome.message)
            return
        self.state = "error" if outcome.refused else "ready"
        self.message = outcome.message
        self._notify()

    def _load(self, reload_names: bool, message: str | None = None) -> None:
        self._generation += 1
        generation = self._generation
        self.state = "loading"
        self._notify()
        self._dispatcher.run_in_background(
            lambda: self._read(reload_names or not self._names),
            lambda outcome: self._loaded(generation, outcome, message),
        )

    def _read(self, with_names: bool) -> _Loaded | _Failed:
        try:
            items = call(self._mediator, ListReviewItems())
        except CallFailed as failed:
            return _Failed(failed.message)
        except Exception:
            log_unexpected("reading the review queue")
            return _Failed(UNEXPECTED_ERROR)
        names: dict[str, str] | None = None
        if with_names:
            try:
                names = {view.source: view.name for view in call(self._mediator, ListSourcesHealth())}
            except CallFailed:
                names = {}
            except Exception:
                log_unexpected("reading the source names")
                names = {}
        return _Loaded(items, names)

    def _loaded(self, generation: int, outcome: _Loaded | _Failed, message: str | None) -> None:
        if generation != self._generation:
            return
        match outcome:
            case _Failed(failure):
                self.state = "error"
                self.message = failure
            case _Loaded(items, names):
                if names is not None:
                    self._names = names
                self._items = items
                previous = self.rows
                self.rows = build_review_rows(items, self._names)
                self.selected = self._next_selection(previous)
                self.state = "ready"
                self.message = message or self._carried_message
                self._carried_message = None
        self._notify()

    def _next_selection(self, previous: tuple[ReviewRowModel, ...]) -> UUID | None:
        if not self.rows:
            return None
        if any(row.item_id == self.selected for row in self.rows):
            return self.selected
        index = next((i for i, row in enumerate(previous) if row.item_id == self.selected), 0)
        return self.rows[min(index, len(self.rows) - 1)].item_id
