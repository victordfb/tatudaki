from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.formatting import format_instant, parse_deadline
from cava.desktop.messages import CEP_NOTICE, FIX_SETTINGS, UNEXPECTED_ERROR, UNREADABLE_FILE
from cava.desktop.plan_screen_model import PlanScreenModel, build_plan_screen_model

type PlanningState = Literal["idle", "planning", "plan_ready", "error"]


@dataclass(frozen=True, slots=True)
class _Planned:
    plan: BuyPlanView


@dataclass(frozen=True, slots=True)
class _Failed:
    message: str


class ShoppingListViewModel:
    """Screen 1: the pasted list and its options; `plan()` reads, plans and fetches the plan off the UI thread."""

    def __init__(
        self,
        mediator: Mediator,
        dispatcher: Dispatcher,
        clock: Clock,
        planning_enabled: bool = True,
        workshop_cep_missing: bool = False,
    ) -> None:
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._clock = clock
        self._planning_enabled = planning_enabled
        self._workshop_cep_missing = workshop_cep_missing
        self._text = ""
        self._file_content: bytes | None = None
        self.name = ""
        self.deadline_text = ""
        self.include_stale = False
        self.state: PlanningState = "idle"
        self.message: str | None = None
        self.plan_view: BuyPlanView | None = None
        self.plan_screen: PlanScreenModel | None = None
        self._listeners: list[Callable[[], None]] = []

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        self._text = value
        self._file_content = None

    @property
    def notice(self) -> str | None:
        """Shown with a plan made while the workshop CEP is empty, so its shipping did not come from quotes."""
        return CEP_NOTICE if self.state == "plan_ready" and self._workshop_cep_missing else None

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def load_file(self, path: Path) -> bool:
        """Takes the file as bytes, as `ReadShoppingList` decides its encoding and separator."""
        try:
            content = path.read_bytes()
        except OSError:
            self._fail(UNREADABLE_FILE)
            return False
        self._file_content = content
        self._text = ""
        self._set(state="idle", message=None)
        return True

    def default_name(self) -> str:
        return f"Lista {format_instant(self._clock.now())}"

    def plan(self) -> None:
        if self.state == "planning":
            return
        if not self._planning_enabled:
            self._fail(FIX_SETTINGS)
            return
        match parse_deadline(self.deadline_text):
            case Err(message):
                self._fail(message)
                return
            case Ok(deadline):
                pass
        content: str | bytes = self._file_content if self._file_content is not None else self._text
        name = self.name.strip() or self.default_name()
        include_stale = self.include_stale
        self._set(state="planning", message=None)
        self._dispatcher.run_in_background(lambda: self._work(content, name, deadline, include_stale), self._finish)

    def _work(self, content: str | bytes, name: str, deadline: date | None, include_stale: bool) -> _Planned | _Failed:
        try:
            read = call(self._mediator, ReadShoppingList(content))
            request = CreateBuyPlan(name, read.lines, "purchase", (), include_stale, deadline)
            created = call(self._mediator, request)
            return _Planned(call(self._mediator, GetPlan(created.buy_plan_id)))
        except CallFailed as failed:
            return _Failed(failed.message)
        except Exception:
            log_unexpected("planning a shopping list")
            return _Failed(UNEXPECTED_ERROR)

    def _finish(self, outcome: _Planned | _Failed) -> None:
        match outcome:
            case _Planned(plan):
                self.plan_view = plan
                self.plan_screen = build_plan_screen_model(plan, None, ())
                self._set(state="plan_ready", message=None)
            case _Failed(message):
                self._fail(message)

    def _fail(self, message: str) -> None:
        self._set(state="error", message=message)

    def _set(self, state: PlanningState, message: str | None) -> None:
        self.state = state
        self.message = message
        for listener in self._listeners:
            listener()
