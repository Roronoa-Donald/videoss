"""Gestionnaire multiplateforme de raccourcis globaux avec sélection intelligente et repli gracieux."""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable

from vcam.config import HotkeysConfig
from vcam.hotkey_reporting import project_binding_report, read_registration_status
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
        self._configured_bindings: dict[str, dict[str, str]] = {}
        self._last_refusals: dict[str, str] = {}
        self._report_disabled = True
        self._report_ready = False
        self._report_epoch = 0
        self._report_revision = 0
        self._report_backend: HotkeyBackend | None = None
        self._report_backend_name = "none"
        self._report_lock = threading.Lock()

    def _build_bindings(
        self, actions: dict[str, tuple[str, Callable[[], None]]]
    ) -> tuple[list[HotkeyBinding], dict[str, dict[str, str]]]:
        mapping = {
            "toggle": self.cfg.toggle,
            "real_cam": self.cfg.real_cam,
            "content": self.cfg.content,
            "black": self.cfg.black,
        }
        native_windows = self.cfg.backend == "win32" or (
            self.cfg.backend == "auto" and sys.platform == "win32"
        )
        if native_windows and self.cfg.toggle and "toggle" in actions:
            mapping["toggle_backup"] = self.cfg.toggle_backup
            actions = {**actions, "toggle_backup": ("Bascule de secours", actions["toggle"][1])}
        bindings: list[HotkeyBinding] = []
        configured: dict[str, dict[str, str]] = {}
        for action_id, hotkey_str in mapping.items():
            if action_id not in actions:
                continue
            if not hotkey_str:
                configured[action_id] = {"key": "", "state": "disabled"}
                continue
            desc, cb = actions[action_id]
            try:
                spec = parse_hotkey(hotkey_str if isinstance(hotkey_str, str) else "")
                # Le secours ne doit jamais remplacer une action explicite.
                if native_windows and (not spec.key.isascii() or any(b.spec == spec for b in bindings)):
                    raise ValueError
            except ValueError:
                logger.warning("Configuration de raccourci invalide pour '%s'.", action_id)
                configured[action_id] = {"key": "", "state": "invalid"}
                continue
            configured[action_id] = {
                "key": spec.canonical,
                "state": "unverified",
            }
            bindings.append(
                HotkeyBinding(action_id=action_id, description=desc, spec=spec, callback=cb)
            )
        return bindings, configured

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
            # Un seul propriétaire des raccourcis, y compris pendant les nouvelles tentatives.
            return [Win32HotkeyBackend()]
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
        with self._report_lock:
            self._report_epoch += 1
            epoch = self._report_epoch
            self._report_revision += 1
            self._report_ready = False
            self._report_backend = None
            self._report_backend_name = "none"
            self._configured_bindings = {}
            self._last_refusals = {}
            self._report_disabled = self.cfg.backend == "none"
            self.warning_message = None
        bindings, configured = self._build_bindings(actions)
        with self._report_lock:
            if epoch == self._report_epoch:
                self._configured_bindings = configured
                self._report_revision += 1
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
                with self._report_lock:
                    if epoch == self._report_epoch:
                        if errors:
                            self.warning_message = "Tentatives précédentes : " + " ; ".join(errors)
                        self._report_backend = backend
                        self._report_backend_name = backend.backend_name
                        self._report_ready = True
                        self._report_revision += 1
                return self.active_backend_name
            except Exception:
                errors.append(f"{backend.backend_name} : démarrage non confirmé")
                observed, _ = read_registration_status(lambda: backend.registration_status())
                with self._report_lock:
                    if epoch == self._report_epoch:
                        self._last_refusals.update(
                            {action: state for action, state in observed.items() if state == "refused"}
                        )
                        self._report_revision += 1
                try:
                    backend.stop()
                except Exception:
                    pass

        self.active_backend_name = "none"
        self.active_bindings = []
        with self._report_lock:
            if epoch == self._report_epoch:
                if errors:
                    self.warning_message = (
                        "Raccourcis globaux inactifs (" + " ; ".join(errors) + "). "
                        "Utilisez les contrôles visibles de l'application."
                    )
                else:
                    self.warning_message = (
                        "Aucun backend disponible : raccourcis globaux non confirmés."
                    )
                self._report_revision += 1
        return "none"

    def request_refresh(self) -> None:
        backend = self._backend
        if not isinstance(backend, Win32HotkeyBackend):
            raise RuntimeError("Les raccourcis natifs Windows ne sont pas actifs.")
        backend.request_refresh()

    def summary(self) -> dict[str, object]:
        # Aucun appel au backend sous ce verrou de reporting.
        with self._report_lock:
            revision = self._report_revision
            backend = self._report_backend
            backend_name = self._report_backend_name
            configured = self._configured_bindings
            disabled = self._report_disabled
            ready = self._report_ready
            observed = self._last_refusals.copy()
            warning = self.warning_message

        registration_warning = None
        details = {}
        if backend is not None and ready and not disabled:
            if isinstance(backend, Win32HotkeyBackend):
                snapshot, details = backend.snapshot()
                observed, registration_warning = read_registration_status(lambda: snapshot)
            else:
                observed, registration_warning = read_registration_status(backend.registration_status)
        states, confirmed = project_binding_report(
            configured, observed, disabled=disabled, current=True,
            generation=revision, observation_generation=revision,
        )
        warnings = [w for w in (warning, registration_warning) if w]
        with self._report_lock:
            if self._report_revision != revision:
                # Un relevé ancien ne peut confirmer ni refuser une autre génération.
                states, confirmed = project_binding_report(
                    self._configured_bindings, {},
                    disabled=self._report_disabled, current=False,
                    generation=self._report_revision, observation_generation=revision,
                )
                backend_name = self._report_backend_name
                details = {}
                warnings = ["Configuration ou état modifié pendant le relevé ; enregistrement non confirmé."]
            return {
                "backend": backend_name,
                **details,
                "bindings": confirmed,
                "binding_states": states,
                "warning": " ; ".join(warnings) or None,
            }

    def stop(self) -> None:
        with self._report_lock:
            self._report_epoch += 1
            self._report_revision += 1
            self._report_ready = False
            self._report_disabled = True
            self._report_backend = None
            self._report_backend_name = "none"
            self._last_refusals = {}
            self.warning_message = None
        self.active_bindings = []
        backend = self._backend
        self._backend = None
        if backend is not None:
            try:
                backend.stop()
            except Exception:
                pass
        self.active_backend_name = "none"
