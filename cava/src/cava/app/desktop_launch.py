import getpass
import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from cava.app.alert_settings import AlertSettings, default_alert_settings, load_alert_settings
from cava.app.composition_root import (
    build_alert_channels,
    build_cashback_providers,
    build_collected_offer_catalog,
    build_coupon_providers,
    build_discounts_cashback_catalog,
    build_mediator,
    build_recorded_shipping_estimates,
    build_scheduler,
    build_shipping_quoter,
    build_source_connectors,
    build_stored_coupon_catalog,
)
from cava.app.database import create_database_engine, upgrade_database
from cava.app.monitoring_settings import MonitoringSettings, default_monitoring_settings, load_monitoring_settings
from cava.app.shipping_settings import ShippingSettings, load_shipping_settings
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.shared_kernel.clock import Clock, SaoPauloClock
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop import DesktopUnavailable
from cava.desktop import main as run_desktop
from cava.desktop.runtime import DesktopRuntime

_logger = logging.getLogger(__name__)

HOME_VARIABLE = "CAVA_HOME"
FALLBACK_OPERATOR = "cava"
MONITORING_FILE = "monitoring-settings.json"
ALERT_FILE = "alert-settings.json"
SHIPPING_FILE = "shipping-settings.json"


@dataclass(frozen=True, slots=True)
class AppPaths:
    data_directory: Path

    @property
    def database(self) -> Path:
        return self.data_directory / "cava.db"

    @property
    def browser_profiles(self) -> Path:
        return self.data_directory / "browser-profiles"

    @property
    def monitoring_settings(self) -> Path:
        return self.data_directory / MONITORING_FILE

    @property
    def alert_settings(self) -> Path:
        return self.data_directory / ALERT_FILE

    @property
    def shipping_settings(self) -> Path:
        return self.data_directory / SHIPPING_FILE


def resolve_app_paths(
    environment: Mapping[str, str] | None = None, platform: str = sys.platform, home: Path | None = None
) -> AppPaths:
    """`CAVA_HOME`, else `%LOCALAPPDATA%\\Cava` on Windows, else `~/.local/share/cava`."""
    env = {} if environment is None else environment
    if env.get(HOME_VARIABLE):
        return AppPaths(Path(env[HOME_VARIABLE]))
    if platform == "win32" and env.get("LOCALAPPDATA"):
        return AppPaths(Path(env["LOCALAPPDATA"]) / "Cava")
    user_home = Path.home() if home is None else home
    if platform == "win32":
        return AppPaths(user_home / "AppData" / "Local" / "Cava")
    return AppPaths(user_home / ".local" / "share" / "cava")


def _current_operator() -> str:
    try:
        return getpass.getuser() or FALLBACK_OPERATOR
    except OSError, KeyError:
        return FALLBACK_OPERATOR


@dataclass(frozen=True, slots=True)
class _Settings:
    monitoring: MonitoringSettings
    alerts: AlertSettings
    shipping: ShippingSettings | None
    problems: tuple[str, ...]
    planning_enabled: bool


def build_desktop_runtime(
    paths: AppPaths, clock: Clock | None = None, platform: str = sys.platform, operator: str | None = None
) -> DesktopRuntime:
    """Builds everything the window runs on; it opens no browser and does not start the scheduler."""
    clock = SaoPauloClock() if clock is None else clock
    paths.data_directory.mkdir(parents=True, exist_ok=True)
    settings = _load_settings(paths)
    engine = create_database_engine(paths.database)
    upgrade_database(engine)
    browser = BrowserSettings(profiles_directory=paths.browser_profiles)
    connectors = build_source_connectors(browser, clock)
    shipping = settings.shipping
    catalog = build_collected_offer_catalog(
        engine,
        connectors.sources(),
        () if shipping is None else shipping.rates,
        () if shipping is None else shipping.estimates,
        build_recorded_shipping_estimates(engine),
    )
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=catalog,
        coupon_catalog=build_stored_coupon_catalog(engine),
        cashback_catalog=build_discounts_cashback_catalog(engine),
        source_connectors=connectors,
        cashback_providers=build_cashback_providers(browser, clock),
        coupon_providers=build_coupon_providers(browser, clock),
        shipping_quoter=None
        if shipping is None
        else build_shipping_quoter(engine, connectors, shipping.workshop_cep, clock),
        monitoring_settings=settings.monitoring,
        alert_channels=build_alert_channels(settings.alerts, platform),
    )
    return DesktopRuntime(
        mediator=mediator,
        scheduler=build_scheduler(mediator, clock),
        clock=clock,
        operator=_current_operator() if operator is None else operator,
        data_directory=paths.data_directory,
        settings_problems=settings.problems,
        planning_enabled=settings.planning_enabled,
    )


def _load_settings(paths: AppPaths) -> _Settings:
    """A missing file is the default (monitoring, alerts) or a banner (shipping); a malformed one disables planning."""
    problems: list[str] = []
    malformed = False

    monitoring = default_monitoring_settings()
    if paths.monitoring_settings.is_file():
        match load_monitoring_settings(paths.monitoring_settings):
            case Ok(loaded):
                monitoring = loaded
            case Err(rejected):
                problems.append(rejected.message)
                malformed = True

    alerts = default_alert_settings()
    match load_alert_settings(paths.alert_settings):
        case Ok(loaded_alerts):
            alerts = loaded_alerts
        case Err(rejected_alerts):
            problems.append(rejected_alerts.message)
            malformed = True

    shipping: ShippingSettings | None = None
    if paths.shipping_settings.is_file():
        match load_shipping_settings(paths.shipping_settings):
            case Ok(loaded_shipping):
                shipping = loaded_shipping
            case Err(rejected_shipping):
                problems.append(rejected_shipping.message)
                malformed = True
    else:
        problems.append(f"{SHIPPING_FILE} não encontrado em {paths.data_directory}")

    return _Settings(monitoring, alerts, shipping, tuple(problems), planning_enabled=not malformed)


def main(
    paths: AppPaths | None = None,
    runtime_builder: Callable[[AppPaths], DesktopRuntime] = build_desktop_runtime,
    run: Callable[[DesktopRuntime], int] = run_desktop,
) -> int:
    """`python -m cava.app`: no arguments and no flags, the data folder comes from `CAVA_HOME` or the platform."""
    try:
        app_paths = resolve_app_paths(os.environ) if paths is None else paths
    except RuntimeError, OSError, KeyError:
        message = f"Não foi possível determinar a pasta do usuário; defina {HOME_VARIABLE}."
        _logger.error("%s", message)
        print(message, file=sys.stderr)
        return 1
    try:
        return run(runtime_builder(app_paths))
    except DesktopUnavailable as unavailable:
        _logger.error("%s", unavailable)
        print(unavailable, file=sys.stderr)
        return 1
