import dataclasses
import getpass
import logging
import logging.handlers
import os
import sys
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from cava.app.alert_settings import AlertSettings, default_alert_settings, load_alert_settings
from cava.app.app_paths import (
    ALERT_FILE,
    MONITORING_FILE,
    SHIPPING_FILE,
    AppPaths,
)
from cava.app.composition_root import (
    build_alert_channels,
    build_cashback_providers,
    build_collected_offer_catalog,
    build_coupon_providers,
    build_discounts_cashback_catalog,
    build_mediator,
    build_offer_refresher,
    build_recorded_shipping_estimates,
    build_scheduler,
    build_shipping_quoter,
    build_source_connectors,
    build_stored_coupon_catalog,
)
from cava.app.database import create_database_engine, upgrade_database
from cava.app.monitoring_settings import MonitoringSettings, default_monitoring_settings, load_monitoring_settings
from cava.app.playwright_browser_installer import BROWSERS_VARIABLE, PlaywrightBrowserInstaller
from cava.app.profile_browser_launcher import ProfileBrowserLauncher
from cava.app.settings_files import FileSettingsGateway
from cava.app.shipping_settings import ShippingSettings, load_shipping_settings
from cava.app.smoke import is_smoke_test, run_smoke_test
from cava.app.source_homes import SOURCE_HOMES
from cava.app.windows_autostart import create_autostart
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.shared_kernel.clock import Clock, SaoPauloClock
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop import DesktopUnavailable, acquire_instance_lock, run_first_run
from cava.desktop import main as run_desktop
from cava.desktop.browser_port import AutostartPort, BrowserInstaller
from cava.desktop.first_run_view_model import FirstRunServices
from cava.desktop.instance_port import InstanceLockAcquirer
from cava.desktop.runtime import DesktopRuntime

__all__ = [
    "ALERT_FILE",
    "MONITORING_FILE",
    "SHIPPING_FILE",
    "AppPaths",
    "application",
    "build_desktop_runtime",
    "main",
    "resolve_app_paths",
]

_logger = logging.getLogger(__name__)

HOME_VARIABLE = "CAVA_HOME"
FALLBACK_OPERATOR = "cava"
BACKGROUND_ARGUMENT = "--background"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
START_FAILED = "Não foi possível iniciar o Cava (could not start). Veja o registro: {log}"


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


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def build_browser_installer(paths: AppPaths, frozen: bool) -> BrowserInstaller | None:
    """Chromium is managed by Cava only in the packaged app; from source `playwright install chromium` does it."""
    return PlaywrightBrowserInstaller(paths.browsers) if frozen else None


def build_first_run_services(paths: AppPaths, frozen: bool, platform: str = sys.platform) -> FirstRunServices:
    autostart = create_autostart(platform, frozen)
    return FirstRunServices(
        FileSettingsGateway(paths, autostart), build_browser_installer(paths, frozen), paths.data_directory
    )


def build_desktop_runtime(
    paths: AppPaths,
    clock: Clock | None = None,
    platform: str = sys.platform,
    operator: str | None = None,
    frozen: bool | None = None,
    autostart: AutostartPort | None = None,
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
    workshop_cep = None if shipping is None else shipping.workshop_cep
    packaged = is_frozen() if frozen is None else frozen
    installer = build_browser_installer(paths, packaged)
    autostart_port = create_autostart(platform, packaged) if autostart is None else autostart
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
        if workshop_cep is None
        else build_shipping_quoter(engine, connectors, workshop_cep, clock),
        offer_refresher=build_offer_refresher(engine, connectors, clock),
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
        settings=FileSettingsGateway(paths, autostart_port),
        browser=installer,
        workshop_cep_missing=shipping is not None and workshop_cep is None,
        browser_installed=installer is None or installer.is_installed(),
        browser_launcher=ProfileBrowserLauncher(browser.profiles_directory, SOURCE_HOMES),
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


def configure_logging(paths: AppPaths) -> logging.Handler | None:
    """A rotating UTF-8 file under the data folder; returns None (and logs to stderr) when it cannot be opened."""
    try:
        paths.log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            paths.log_file, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
        )
    except OSError as unwritable:
        print(f"Não foi possível abrir o registro em {paths.log_file}: {unwritable}", file=sys.stderr)
        return None
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root = logging.getLogger()
    for existing in root.handlers:
        if isinstance(existing, logging.handlers.RotatingFileHandler) and existing.baseFilename == handler.baseFilename:
            handler.close()
            return existing
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
    root.addHandler(handler)
    return handler


def main(
    paths: AppPaths | None = None,
    runtime_builder: Callable[[AppPaths], DesktopRuntime] = build_desktop_runtime,
    run: Callable[[DesktopRuntime], int] = run_desktop,
    *,
    argv: Sequence[str] = (),
    environment: MutableMapping[str, str] | None = None,
    frozen: bool | None = None,
    acquire_lock: InstanceLockAcquirer | None = None,
    first_run: Callable[[FirstRunServices], bool] | None = None,
) -> int:
    """`python -m cava.app`: the data folder comes from `CAVA_HOME` or the platform.

    The only argument is `--background` (start in the tray, for autostart); anything else is ignored. The only
    environment switch is `CAVA_SMOKE_TEST=1`, which the packaged-app check of CI uses. Startup order: paths,
    logging, smoke test, browser folder, single-instance lock, first-run wizard, runtime, window. `acquire_lock`
    and `first_run` are None when nobody asks for them (tests); `application()` wires the real ones.
    """
    env = os.environ if environment is None else environment
    packaged = is_frozen() if frozen is None else frozen
    try:
        app_paths = resolve_app_paths(env) if paths is None else paths
    except RuntimeError, OSError, KeyError:
        message = f"Não foi possível determinar a pasta do usuário; defina {HOME_VARIABLE}."
        _logger.error("%s", message)
        print(message, file=sys.stderr)
        return 1
    configure_logging(app_paths)
    if is_smoke_test(env):
        return run_smoke_test(app_paths, runtime_builder)
    background = BACKGROUND_ARGUMENT in argv
    lock = None
    try:
        if packaged and BROWSERS_VARIABLE not in env:
            env[BROWSERS_VARIABLE] = str(app_paths.browsers)
        if acquire_lock is not None:
            app_paths.data_directory.mkdir(parents=True, exist_ok=True)
            lock = acquire_lock(app_paths.instance_lock, background)
            if lock is None:
                return 0
        if first_run is not None and not app_paths.shipping_settings.exists():
            finished = first_run(build_first_run_services(app_paths, packaged))
            if not finished:
                return 0
        runtime = runtime_builder(app_paths)
        if background:
            runtime = dataclasses.replace(runtime, start_in_background=True)
        return run(runtime)
    except DesktopUnavailable as unavailable:
        _logger.error("%s", unavailable)
        print(unavailable, file=sys.stderr)
        return 1
    except Exception:
        _logger.exception("The application could not start or stopped with an error")
        print(START_FAILED.format(log=app_paths.log_file), file=sys.stderr)
        return 1
    finally:
        if lock is not None:
            lock.release()


def application(argv: Sequence[str] | None = None) -> int:
    """The real entry point: `main` with the single-instance lock and the first-run wizard."""
    return main(
        argv=sys.argv[1:] if argv is None else argv, acquire_lock=acquire_instance_lock, first_run=run_first_run
    )
