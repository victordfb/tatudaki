from dataclasses import dataclass
from pathlib import Path

from cava.core.monitoring.application.ports.scheduler import Scheduler
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator
from cava.desktop.browser_launcher import BrowserLauncher
from cava.desktop.browser_port import BrowserInstaller
from cava.desktop.settings_port import SettingsGateway


@dataclass(frozen=True, slots=True)
class DesktopRuntime:
    """What the window needs, built outside it (`cava.app`) because the desktop may not import the composition."""

    mediator: Mediator
    scheduler: Scheduler
    clock: Clock
    operator: str
    data_directory: Path
    settings_problems: tuple[str, ...] = ()
    planning_enabled: bool = True
    settings: SettingsGateway | None = None
    browser: BrowserInstaller | None = None
    workshop_cep_missing: bool = False
    browser_installed: bool = True
    start_in_background: bool = False
    browser_launcher: BrowserLauncher | None = None
