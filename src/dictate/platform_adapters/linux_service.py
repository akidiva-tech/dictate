"""systemd user service installer."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from dictate.core.config import AppConfig
from dictate.core.interfaces import Capabilities

logger = logging.getLogger(__name__)
SERVICE_NAME = "dictate.service"
_SYSTEMCTL_TIMEOUT_S = 10

# WHY graphical-session.target: the daemon needs the user's display and keyboard, so it
# must start after login to a desktop, not at boot. DISPLAY/XAUTHORITY come from the
# user manager environment (most desktops import them automatically at login).
SERVICE_TEMPLATE = """[Unit]
Description=Dictate - local-first voice dictation daemon
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart={exec_start} run
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=graphical-session.target
"""


class LinuxServiceInstaller:
    def __init__(self, config: AppConfig | None = None) -> None:
        self._config = config

    def service_path(self) -> Path:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return base / "systemd" / "user" / SERVICE_NAME

    def render(self) -> str:
        return SERVICE_TEMPLATE.format(exec_start=self._exec_start())

    @staticmethod
    def _exec_start() -> str:
        found = shutil.which("dictate")
        return found if found else f"{sys.executable} -m dictate.cli"

    def install(self) -> bool:
        try:
            path = self.service_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.render())
            self._systemctl("daemon-reload")
            self._systemctl("enable", SERVICE_NAME)
        except (OSError, subprocess.SubprocessError):
            logger.exception("service_install_failed")
            return False
        return True

    def uninstall(self) -> bool:
        try:
            self._systemctl("disable", "--now", SERVICE_NAME, check=False)
            self.service_path().unlink(missing_ok=True)
            self._systemctl("daemon-reload")
        except (OSError, subprocess.SubprocessError):
            logger.exception("service_uninstall_failed")
            return False
        return True

    def is_installed(self) -> bool:
        if not self.service_path().exists():
            return False
        try:
            result = self._systemctl("is-enabled", SERVICE_NAME, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0

    @staticmethod
    def _systemctl(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["systemctl", "--user", *args],
            check=check,
            capture_output=True,
            text=True,
            timeout=_SYSTEMCTL_TIMEOUT_S,
        )

    def capabilities(self) -> Capabilities:
        flags = {"install", "uninstall", "status"}
        if shutil.which("systemctl"):
            flags.add("systemd_user")
        return Capabilities("linux-systemd-service", frozenset(flags))
