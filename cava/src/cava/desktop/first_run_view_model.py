from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from cava.desktop.browser_port import BrowserInstaller
from cava.desktop.browser_setup_view_model import BrowserSetupViewModel
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import FIRST_RUN_SEED_FAILED
from cava.desktop.settings_port import NotSaved, Saved, SettingsGateway, form_problems, normalize_cep

type Step = Literal["welcome", "cep", "browser", "options"]


@dataclass(frozen=True, slots=True)
class FirstRunServices:
    """What the wizard needs before the runtime exists; `browser` is None when Chromium is not managed (source runs)."""

    settings: SettingsGateway
    browser: BrowserInstaller | None
    data_directory: Path


class FirstRunViewModel:
    """The first-run wizard: welcome, optional workshop CEP, Chromium download, options; finishing seeds the files."""

    def __init__(self, services: FirstRunServices, dispatcher: Dispatcher) -> None:
        self._services = services
        self._overview = services.settings.load()
        self.data_directory = services.data_directory
        self.browser = None if services.browser is None else BrowserSetupViewModel(services.browser, dispatcher)
        self.steps: tuple[Step, ...] = (
            ("welcome", "cep") + (("browser",) if self.browser is not None else ()) + ("options",)
        )
        self.index = 0
        self.cep_text = ""
        self.cep_error: str | None = None
        self.windows_notifications = self._overview.form.windows_notifications
        self.autostart: bool | None = False if self._overview.form.autostart is not None else None
        self.finished = False
        self.error: str | None = None
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    @property
    def step(self) -> Step:
        return self.steps[self.index]

    @property
    def is_last(self) -> bool:
        return self.index == len(self.steps) - 1

    def next(self) -> bool:
        """Moves on; a typed CEP that is not valid blocks the step. Returns whether it moved."""
        if self.step == "cep" and not self._cep_is_valid():
            self._notify()
            return False
        if self.is_last:
            return False
        self.index += 1
        self._notify()
        return True

    def back(self) -> None:
        if self.index > 0:
            self.index -= 1
            self._notify()

    def finish(self) -> bool:
        """Seeds the three settings files; on failure the wizard stays on the last step with the reason."""
        if not self.is_last or not self._cep_is_valid():
            return False
        form = replace(
            self._overview.form,
            workshop_cep=normalize_cep(self.cep_text),
            windows_notifications=self.windows_notifications,
            autostart=self.autostart,
        )
        outcome = self._services.settings.save(form)
        match outcome:
            case Saved():
                self.error = None
                self.finished = True
            case NotSaved(problems):
                self.error = FIRST_RUN_SEED_FAILED.format(reason=problems[0].message)
        self._notify()
        return self.finished

    def cancel_download(self) -> None:
        if self.browser is not None:
            self.browser.cancel()

    def _cep_is_valid(self) -> bool:
        form = replace(self._overview.form, workshop_cep=normalize_cep(self.cep_text))
        problems = [problem for problem in form_problems(form) if problem.field == "workshop_cep"]
        self.cep_error = problems[0].message if problems else None
        return not problems

    def _notify(self) -> None:
        for listener in self._listeners:
            listener()
