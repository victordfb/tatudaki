import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule, RuleAdded, RuleChanged
from cava.core.discounts.application.commands.set_cashback_enabled import SetCashbackEnabled
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView, ListCashbackRules
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.calls import CallFailed, call, log_unexpected
from cava.desktop.cashback_model import CashbackForm, CashbackRuleRowModel, build_cashback_rows
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import (
    PROVIDER_ALREADY,
    PROVIDER_SWITCHED_OFF,
    PROVIDER_SWITCHED_ON,
    RULE_ADDED,
    RULE_CHANGED,
    RULE_UNCHANGED,
    UNEXPECTED_ERROR,
)
from cava.desktop.observable import Observable

type CashbackState = Literal["idle", "loading", "ready", "error"]


@dataclass(frozen=True, slots=True)
class _Done:
    message: str | None
    error: str | None
    action_error: str | None
    rules: tuple[CashbackRuleView, ...] | None
    sources: tuple[str, ...] | None


class CashbackViewModel(Observable):
    """Screen 6, third tab: the current cashback rules, typing one in, and switching a provider on or off."""

    def __init__(self, mediator: Mediator, dispatcher: Dispatcher) -> None:
        super().__init__()
        self._mediator = mediator
        self._dispatcher = dispatcher
        self._generation = 0
        self._work_lock = threading.Lock()
        self.rows: tuple[CashbackRuleRowModel, ...] = ()
        self.sources: tuple[str, ...] = ()
        self.state: CashbackState = "idle"
        self.message: str | None = None
        self.error: str | None = None

    def refresh(self) -> None:
        self._run(None)

    def add(self, form: CashbackForm) -> None:
        match form.to_command():
            case Err(problem):
                self.error = problem
                self.message = None
                self._notify()
            case Ok(command):
                self._run(lambda: self._add(command))

    def set_enabled(self, provider: str, enabled: bool) -> None:
        self._run(lambda: self._switch(provider, enabled))

    def _add(self, command: AddCashbackRule) -> str:
        outcome = call(self._mediator, command)
        match outcome:
            case RuleAdded(version):
                return RULE_ADDED.format(version=version)
            case RuleChanged(version):
                return RULE_CHANGED.format(version=version)
            case _:
                return RULE_UNCHANGED

    def _switch(self, provider: str, enabled: bool) -> str:
        switched = call(self._mediator, SetCashbackEnabled(provider, enabled))
        if not switched.changed:
            return PROVIDER_ALREADY
        return (PROVIDER_SWITCHED_ON if enabled else PROVIDER_SWITCHED_OFF).format(provider=switched.provider)

    def _run(self, action: Callable[[], str] | None) -> None:
        self._generation += 1
        generation = self._generation
        self.state = "loading"
        self._notify()
        self._dispatcher.run_in_background(lambda: self._work(action), lambda done: self._finish(generation, done))

    def _work(self, action: Callable[[], str] | None) -> _Done:
        with self._work_lock:
            return self._work_locked(action)

    def _work_locked(self, action: Callable[[], str] | None) -> _Done:
        message: str | None = None
        error: str | None = None
        if action is not None:
            try:
                message = action()
            except CallFailed as failed:
                error = failed.message
            except Exception:
                log_unexpected("changing a cashback rule")
                error = UNEXPECTED_ERROR
        action_error = error
        rules: tuple[CashbackRuleView, ...] | None = None
        sources: tuple[str, ...] | None = None
        try:
            rules = call(self._mediator, ListCashbackRules())
            sources = tuple(view.name for view in call(self._mediator, ListSourcesHealth()))
        except CallFailed as failed:
            error = error or failed.message
        except Exception:
            log_unexpected("reading the cashback rules")
            error = error or UNEXPECTED_ERROR
        return _Done(message, error, action_error, rules, sources)

    def _finish(self, generation: int, done: _Done) -> None:
        if generation == self._generation:
            if done.rules is not None:
                self.rows = build_cashback_rows(done.rules)
            if done.sources is not None:
                self.sources = done.sources
            self.message = done.message
            self.error = done.error
            self.state = "error" if done.error else "ready"
        else:
            if done.message is not None:
                self.message = done.message
                self.error = None
            if done.action_error is not None:
                self.error = done.action_error
                self.message = None
        self._notify()
