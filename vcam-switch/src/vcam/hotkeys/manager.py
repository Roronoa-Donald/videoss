"""Gestionnaire multiplateforme de raccourcis globaux avec sélection intelligente et repli gracieux."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable

from vcam.config import HotkeysConfig
from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding, parse_hotkey
from vcam.hotkeys.evdev_hotkey import EvdevHotkeyBackend
from vcam.hotkeys.portal_hotkey import PortalHotkeyBackend
from vcam.hotkeys.pynput_hotkey import PynputHotkeyBackend
from vcam.hotkeys.win32_hotkey import Win32HotkeyBackend

logger = logging.getLogger("vcam.hotkeys.manager")


class HotkeyManager:
    """Sélectionne et pilote le meilleur backend de raccourcis globaux selon l'OS."""

    def __init__(self, cfg: HotkeysConfig) -> None:
        self.cfg = cfg
        self._backend: HotkeyBackend | None = None
        self.active_backend_name: str = "none"
        self.active_bindings: list[HotkeyBinding] = []
        self.warning_message: str | None = None

    def _build_bindings(self, actions: dict[str, tuple[str, Callable[[], None]]]) -> list[HotkeyBinding]:
        mapping = {
            "toggle": self.cfg.toggle,
            "real_cam": self.cfg.real_cam,
            "content": self.cfg.content,
            "black": self.cfg.black,
        }
        bindings: list[HotkeyBinding] = []
        for action_id, hotkey_str in mapping.items():
            if not hotkey_str or action_id not in actions:
                continue
            desc, cb = actions[action_id]
            try:
                spec = parse_hotkey(hotkey_str)
            except ValueError as exc:
                logger.warning("Raccourci ignoré pour '%s' : %s", action_id, exc)
                continue
            bindings.append(
                HotkeyBinding(action_id=action_id, description=desc, spec=spec, callback=cb)
            )
        return bindings

    def _candidate_backends(self) -> list[HotkeyBackend]:
        choice = (self.cfg.backend or "auto").strip().lower()
        if choice == "none":
            return []
        if choice == "win32":
            return [Win32HotkeyBackend()]
        if choice == "pynput":
            return [PynputHotkeyBackend()]
        if choice == "evdev":
            return [EvdevHotkeyBackend()]
        if choice == "portal":
            return [PortalHotkeyBackend()]

        # Sélection automatique selon OS & serveur d'affichage
        if sys.platform == "win32":
            return [Win32HotkeyBackend(), PynputHotkeyBackend()]
        if sys.platform == "darwin":
            return [PynputHotkeyBackend()]
        if sys.platform.startswith("linux"):
            is_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or (
                os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
            )
            if is_wayland:
                # Sur Wayland : evdev si groupe `input`, sinon portail XDG (sinon CLI/DE shortcut)
                return [EvdevHotkeyBackend(), PortalHotkeyBackend()]
            if os.environ.get("DISPLAY"):
                return [PynputHotkeyBackend(), EvdevHotkeyBackend()]
            return []
        return []

    def start(self, actions: dict[str, tuple[str, Callable[[], None]]]) -> str:
        """Démarre les raccourcis globaux ; ne bloque jamais le moteur vidéo en cas d'indisponibilité."""
        bindings = self._build_bindings(actions)
        if not bindings or self.cfg.backend == "none":
            self.active_backend_name = "none"
            return "none"

        errors: list[str] = []
        for backend in self._candidate_backends():
            try:
                backend.start(bindings)
                self._backend = backend
                self.active_backend_name = backend.backend_name
                self.active_bindings = bindings
                self.warning_message = None
                return self.active_backend_name
            except Exception as exc:
                errors.append(f"{backend.backend_name}: {exc}")
                try:
                    backend.stop()
                except Exception:
                    pass

        self.active_backend_name = "none"
        self.active_bindings = []
        if errors:
            self.warning_message = (
                "Raccourcis globaux inactifs (" + " ; ".join(errors) + "). "
                "Utilisez les commandes CLI (`vcam toggle`) ou associez `vcam toggle` dans les raccourcis de votre bureau."
            )
        else:
            self.warning_message = (
                "Aucun serveur graphique actif : raccourcis globaux désactivés (utilisez `vcam toggle`)."
            )
        return "none"

    def summary(self) -> dict[str, object]:
        return {
            "backend": self.active_backend_name,
            "bindings": {b.action_id: b.spec.canonical for b in self.active_bindings},
            "warning": self.warning_message,
        }

    def stop(self) -> None:
        backend = self._backend
        self._backend = None
        if backend is not None:
            try:
                backend.stop()
            except Exception:
                pass
        self.active_backend_name = "none"
