"""Orchestrateur démon unifiant moteur vidéo/OBS, serveur IPC, raccourcis globaux et notifications."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from vcam.config import AppConfig, get_runtime_dir
from vcam.engine import StandalonePipeline
from vcam.engine.controller import SwitchController
from vcam.hotkeys import HotkeyManager
from vcam.ipc import DaemonNotRunningError, IPCServer, get_active_endpoint, send_command
from vcam.notify import Notifier
from vcam.obs_mode import ObsModeController
from vcam.windows_tray import WindowsTray

logger = logging.getLogger("vcam.daemon")


class VCamDaemon:
    """Cycle de vie complet du serveur vcam (premier plan ou arrière-plan)."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        dummy_output: bool = False,
        enable_hotkeys: bool = True,
        controller: SwitchController | None = None,
        force_tcp_ipc: bool = False,
    ) -> None:
        self.cfg = cfg
        self.dummy_output = dummy_output
        self.enable_hotkeys = enable_hotkeys
        self._stop_event = threading.Event()
        self._notifier = Notifier(enabled=cfg.general.notifications)
        self._hotkeys = HotkeyManager(cfg.hotkeys)
        self._tray: WindowsTray | None = None

        if controller is not None:
            self.controller = controller
        elif cfg.general.mode == "obs":
            self.controller = ObsModeController(cfg, on_event=self._notifier.send)
        else:
            self.controller = StandalonePipeline(
                cfg,
                dummy_output=dummy_output,
                on_event=self._notifier.send,
            )

        self._ipc = IPCServer(
            self._handle_ipc_command,
            mode=cfg.general.mode,
            force_tcp=force_tcp_ipc,
        )

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_event

    @property
    def hotkeys(self) -> HotkeyManager:
        return self._hotkeys

    def _handle_ipc_command(self, cmd: str, args: dict[str, Any]) -> dict[str, Any]:
        if cmd == "status":
            return self.status()
        if cmd == "rebind":
            self._hotkeys.request_refresh()
            return {"requested": True}
        if cmd == "toggle":
            return self.controller.toggle()
        if cmd == "switch":
            slot = str(args.get("slot", "content"))
            target = args.get("target")
            return self.controller.switch(slot, target=str(target) if target is not None else None)
        if cmd == "flip":
            return self.controller.flip()
        if cmd == "stop":
            # Arrêt différé pour laisser la réponse JSON arriver au client CLI
            threading.Timer(0.05, self.request_stop).start()
            return {"stopping": True}
        raise ValueError(f"Commande IPC inconnue : '{cmd}'.")

    def status(self) -> dict[str, Any]:
        st = self.controller.status()
        st["pid"] = os.getpid()
        st["hotkeys"] = self._hotkeys.summary()
        if sys.platform == "win32":
            st["windows_tray"] = self._tray.state if self._tray else "disabled"
        return st

    def start(self, initial_slot: str = "content") -> dict[str, Any]:
        existing = get_active_endpoint()
        if existing is not None:
            raise RuntimeError(
                f"Une instance vcam tourne déjà (PID {existing.pid}). "
                "Utilisez `vcam status`, `vcam toggle` ou `vcam stop`."
            )

        self._stop_event.clear()
        self.controller.start(initial_slot=initial_slot)
        try:
            self._ipc.start()
        except Exception:
            self.controller.stop()
            raise

        actions = {
            "toggle": ("Basculer Contenu <-> Caméra réelle", self._safe_action(self.controller.toggle)),
            "real_cam": ("Activer Caméra réelle", self._safe_action(lambda: self.controller.switch("real"))),
            "content": ("Activer Contenu projeté", self._safe_action(lambda: self.controller.switch("content"))),
            "black": ("Écran noir / Pause", self._safe_action(lambda: self.controller.switch("black"))),
        }
        if self.enable_hotkeys:
            self._hotkeys.start(actions)
        if sys.platform == "win32" and self.cfg.general.windows_tray:
            tray_actions = {name: callback for name, (_, callback) in actions.items()}
            if self.cfg.general.mode == "obs":
                del tray_actions["black"]  # OBS ne garantit pas une scène noire
            if self._hotkeys.active_backend_name == "win32":
                tray_actions["rebind"] = self._safe_action(self._hotkeys.request_refresh)
            tray_actions["stop"] = self.request_stop
            self._tray = WindowsTray()
            self._tray.start(tray_actions)
        return self.status()

    def _safe_action(self, fn):
        def _wrapped() -> None:
            if self._stop_event.is_set():
                return
            try:
                fn()
            except Exception as exc:
                logger.error("Erreur de commande VCam : %s", exc)
                self._notifier.send("VCam — Erreur", str(exc))
        return _wrapped

    def request_stop(self) -> None:
        self._stop_event.set()

    def wait_forever(self) -> None:
        """Attend jusqu'à réception d'un arrêt (IPC `stop` ou signal OS)."""
        prev_sigint = None
        prev_sigterm = None
        if threading.current_thread() is threading.main_thread():
            def _on_signal(_signum: int, _frame: Any) -> None:
                self.request_stop()

            prev_sigint = signal.signal(signal.SIGINT, _on_signal)
            if hasattr(signal, "SIGTERM"):
                prev_sigterm = signal.signal(signal.SIGTERM, _on_signal)
        try:
            while not self._stop_event.is_set():
                self._stop_event.wait(timeout=0.3)
        finally:
            if threading.current_thread() is threading.main_thread():
                if prev_sigint is not None:
                    signal.signal(signal.SIGINT, prev_sigint)
                if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
                    signal.signal(signal.SIGTERM, prev_sigterm)

    def stop(self) -> None:
        self._stop_event.set()
        if self._tray is not None:
            self._tray.stop()
            self._tray = None
        self._hotkeys.stop()
        self._ipc.stop()
        self.controller.stop()


def spawn_background_daemon(
    *,
    config_path: str | Path | None = None,
    extra_args: list[str] | None = None,
    startup_timeout: float = 6.0,
) -> dict[str, Any]:
    """Lance le moteur vcam en processus détaché (Windows & POSIX) et attend qu'IPC réponde."""
    existing = get_active_endpoint()
    if existing is not None:
        raise RuntimeError(
            f"vcam tourne déjà en arrière-plan (PID {existing.pid}). "
            "Lancez `vcam status` ou `vcam stop`."
        )

    log_path = get_runtime_dir() / "vcam.log"
    cmd = [sys.executable, "-m", "vcam", "_serve"]
    if config_path is not None:
        cmd.extend(["--config", str(config_path)])
    if extra_args:
        cmd.extend(extra_args)

    log_fh = log_path.open("wb")
    try:
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": log_fh,
            "stderr": subprocess.STDOUT,
            "close_fds": True,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)
    finally:
        log_fh.close()

    deadline = time.monotonic() + startup_timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = ""
            try:
                tail = log_path.read_text(encoding="utf-8", errors="ignore").strip()[-1200:]
            except OSError:
                pass
            raise RuntimeError(
                f"Le démon vcam s'est arrêté prématurément (code {proc.returncode}).\n"
                f"Log ({log_path}) :\n{tail or '(vide)'}"
            )
        try:
            return send_command("status", timeout=0.5)
        except DaemonNotRunningError:
            time.sleep(0.15)
        except Exception:
            time.sleep(0.15)

    raise RuntimeError(
        f"Délai d'attente dépassé ({startup_timeout:.0f} s) pour le démarrage en arrière-plan. "
        f"Consultez le journal : {log_path}"
    )
