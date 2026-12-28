import base64
import subprocess
import sys

from cava.core.alerts.application.ports.alert_channel import AlertChannelFailure, AlertChannelUnavailable
from cava.core.alerts.domain.alert import Alert
from cava.core.alerts.infrastructure.command_runner import CommandRunner

TITLE_VARIABLE = "CAVA_TOAST_TITLE"
BODY_VARIABLE = "CAVA_TOAST_BODY"
_HEADER = "Cava"

# The alert text reaches the script only through environment variables, never through its source or the command line.
# Unverified on a real Windows machine (M3-2 risks): the AppId is the one Windows PowerShell registers.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$title = [System.Security.SecurityElement]::Escape($env:CAVA_TOAST_TITLE)
$body = [System.Security.SecurityElement]::Escape($env:CAVA_TOAST_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$texts = "<text>$title</text><text>$body</text>"
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'>$texts</binding></visual></toast>")
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""


def encoded_toast_script() -> str:
    return base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")


class WindowsToastChannel:
    channel_id = "windows"

    def __init__(
        self,
        runner: CommandRunner,
        platform: str = sys.platform,
        executable: str = "powershell.exe",
        timeout_seconds: float = 10.0,
    ) -> None:
        self._runner = runner
        self._platform = platform
        self._executable = executable
        self._timeout_seconds = timeout_seconds

    def send(self, alert: Alert) -> None:
        if self._platform != "win32":
            raise AlertChannelUnavailable("Windows notifications work only on Windows")
        arguments = (
            self._executable,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded_toast_script(),
        )
        environment = {TITLE_VARIABLE: _HEADER, BODY_VARIABLE: alert.title}
        try:
            result = self._runner.run(arguments, environment, self._timeout_seconds)
        except subprocess.TimeoutExpired as timeout:
            raise AlertChannelFailure(f"{self._executable} did not finish in {self._timeout_seconds} s") from timeout
        except OSError as error:
            raise AlertChannelFailure(f"cannot start {self._executable}: {error.strerror or error}") from error
        if result.exit_code != 0:
            raise AlertChannelFailure(f"{self._executable} exited with {result.exit_code}: {result.error_text}")
