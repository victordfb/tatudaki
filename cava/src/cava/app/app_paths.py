from dataclasses import dataclass
from pathlib import Path

MONITORING_FILE = "monitoring-settings.json"
ALERT_FILE = "alert-settings.json"
SHIPPING_FILE = "shipping-settings.json"
LOG_DIRECTORY = "logs"
LOG_FILE = "cava.log"
BROWSERS_DIRECTORY = "browsers"
LOCK_FILE = "cava.lock"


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
    def browsers(self) -> Path:
        return self.data_directory / BROWSERS_DIRECTORY

    @property
    def log_file(self) -> Path:
        return self.data_directory / LOG_DIRECTORY / LOG_FILE

    @property
    def monitoring_settings(self) -> Path:
        return self.data_directory / MONITORING_FILE

    @property
    def alert_settings(self) -> Path:
        return self.data_directory / ALERT_FILE

    @property
    def shipping_settings(self) -> Path:
        return self.data_directory / SHIPPING_FILE

    @property
    def instance_lock(self) -> Path:
        return self.data_directory / LOCK_FILE
