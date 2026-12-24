"""Notifications bureau discrètes multiplateformes lors des bascules à l'aveugle."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading

logger = logging.getLogger("vcam.notify")


class Notifier:
    """Envoie des notifications non bloquantes (notify-send / desktop-notifier / PowerShell)."""

    def __init__(self, enabled: bool = True, app_name: str = "VCam Switch") -> None:
        self.enabled = enabled
        self.app_name = app_name
        self._has_notify_send = sys.platform.startswith("linux") and shutil.which("notify-send") is not None
        self._desktop_notifier = None
        if enabled:
            try:
                from desktop_notifier import DesktopNotifierSync

                self._desktop_notifier = DesktopNotifierSync(app_name=app_name)
            except Exception:
                self._desktop_notifier = None

    def send(self, title: str, message: str) -> None:
        if not self.enabled:
            return
        threading.Thread(
            target=self._dispatch,
            args=(title, message),
            name="vcam-notify",
            daemon=True,
        ).start()

    def _dispatch(self, title: str, message: str) -> None:
        try:
            if self._desktop_notifier is not None:
                self._desktop_notifier.send(title=title, message=message)
                return

            if self._has_notify_send:
                subprocess.run(
                    [
                        "notify-send",
                        "-a",
                        self.app_name,
                        "-t",
                        "1800",
                        "-u",
                        "low",
                        title,
                        message,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=False,
                )
                return

            if sys.platform == "darwin" and shutil.which("osascript"):
                safe_t = title.replace('"', '\\"')
                safe_m = message.replace('"', '\\"')
                subprocess.run(
                    [
                        "osascript",
                        "-e",
                        f'display notification "{safe_m}" with title "{safe_t}"',
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=False,
                )
        except Exception:
            logger.debug("Notification ignorée", exc_info=True)
