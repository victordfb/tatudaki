import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from cava.desktop.browser_setup_view_model import BrowserSetupViewModel
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import SETTINGS_NOT_SAVED, SETTINGS_SAVED, SETTINGS_UNREADABLE, UNEXPECTED_ERROR
from cava.desktop.settings_port import (
    FieldProblem,
    NotSaved,
    Saved,
    SaveOutcome,
    SettingsForm,
    SettingsGateway,
    SettingsOverview,
    form_problems,
    normalize_cep,
)

type SettingsState = Literal["loading", "ready", "saving", "saved", "error"]

_logger = logging.getLogger("cava.desktop")


@dataclass(frozen=True, slots=True)
class _LoadFailed:
    reason: str


class SettingsViewModel:
    """The Settings screen: loads and saves through the gateway off the UI thread; changes apply after a restart."""

    def __init__(
        self, gateway: SettingsGateway, dispatcher: Dispatcher, browser: BrowserSetupViewModel | None = None
    ) -> None:
        self._gateway = gateway
        self._dispatcher = dispatcher
        self.browser = browser
        self.overview: SettingsOverview | None = None
        self.form: SettingsForm | None = None
        self.state: SettingsState = "loading"
        self.message: str | None = None
        self.problems: dict[str, str] = {}
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    @property
    def cep_prompt_visible(self) -> bool:
        return self.overview is not None and not self.overview.form.workshop_cep

    @property
    def data_directory(self) -> Path | None:
        return None if self.overview is None else self.overview.data_directory

    @property
    def shipping_file(self) -> Path | None:
        return None if self.overview is None else self.overview.shipping_file

    def load(self) -> None:
        self._set("loading", None)
        self._dispatcher.run_in_background(self._read, self._loaded)

    def edit(self, form: SettingsForm) -> None:
        self.form = form

    def save(self, form: SettingsForm) -> None:
        """Saves the typed values, with the CEP normalized; nothing reaches the gateway while a value is invalid."""
        if self.state == "saving":
            return
        typed = replace(form, workshop_cep=normalize_cep(form.workshop_cep))
        self.form = typed
        problems = form_problems(typed)
        if problems:
            self._show(problems)
            return
        self._set("saving", None)
        self._dispatcher.run_in_background(lambda: self._write(typed), self._saved)

    def _read(self) -> SettingsOverview | _LoadFailed:
        try:
            return self._gateway.load()
        except Exception as error:
            _logger.exception("The settings could not be read")
            return _LoadFailed(str(error))

    def _write(self, form: SettingsForm) -> SaveOutcome:
        try:
            return self._gateway.save(form)
        except Exception as error:
            _logger.exception("The settings could not be saved")
            return NotSaved((FieldProblem("general", SETTINGS_NOT_SAVED.format(reason=str(error))),))

    def _loaded(self, outcome: SettingsOverview | _LoadFailed) -> None:
        match outcome:
            case SettingsOverview():
                self.overview = outcome
                self.form = outcome.form
                self._set("ready", None)
            case _LoadFailed(reason):
                self._set("error", SETTINGS_UNREADABLE.format(reason=reason or UNEXPECTED_ERROR))

    def _saved(self, outcome: SaveOutcome) -> None:
        match outcome:
            case Saved():
                if self.overview is not None and self.form is not None:
                    self.overview = replace(self.overview, form=self.form)
                self._set("saved", SETTINGS_SAVED)
            case NotSaved(problems):
                self._show(problems)

    def _show(self, problems: tuple[FieldProblem, ...]) -> None:
        self.problems = {problem.field: problem.message for problem in problems}
        self.state = "error"
        self.message = problems[0].message
        self._notify()

    def _set(self, state: SettingsState, message: str | None) -> None:
        self.state = state
        self.message = message
        self.problems = {}
        self._notify()

    def _notify(self) -> None:
        for listener in self._listeners:
            listener()
