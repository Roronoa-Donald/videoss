"""Backend natif Windows via Win32 RegisterHotKey (ctypes, zéro admin, zéro hook clavier)."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding, HotkeySpec
from vcam.hotkeys.windows_map import KeyboardMap, read_keyboard_map

logger = logging.getLogger("vcam.hotkeys.win32")

# Constantes Win32 (user32.RegisterHotKey)
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

WIN32_SPECIAL_VK: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "delete": 0x2E,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}


def spec_to_win32(spec: HotkeySpec) -> tuple[int, int]:
    """Convertit un HotkeySpec en (fsModifiers, vk) pour Win32 RegisterHotKey."""
    mods = MOD_NOREPEAT
    if "alt" in spec.modifiers:
        mods |= MOD_ALT
    if "ctrl" in spec.modifiers:
        mods |= MOD_CONTROL
    if "shift" in spec.modifiers:
        mods |= MOD_SHIFT
    if "super" in spec.modifiers:
        mods |= MOD_WIN

    key = spec.key.lower()
    if key in WIN32_SPECIAL_VK:
        vk = WIN32_SPECIAL_VK[key]
    elif len(key) == 1 and key.isdigit():
        vk = ord(key)  # 0x30 - 0x39
    elif len(key) == 1 and key.isalpha():
        vk = ord(key.upper())  # 0x41 - 0x5A
    else:
        raise ValueError(f"Touche non mappable en Win32 VK : '{spec.key}'.")
    return mods, vk


RETRY_SECONDS = 2.0
PM_REMOVE = 1
QS_ALLINPUT = 0x04FF
MWMO_INPUTAVAILABLE = 0x0004
MAPVK_VSC_TO_VK_EX = 3
MODIFIER_VKS = {
    "ctrl": {0x11, 0xA2, 0xA3},
    "alt": {0x12, 0xA4, 0xA5},
    "shift": {0x10, 0xA0, 0xA1},
    "super": {0x5B, 0x5C},
}


def _affected_actions(
    user32: Any, mapping: KeyboardMap, bindings: list[HotkeyBinding]
) -> list[str]:
    """Indice seulement. Une touche peut être réaffectée depuis ou vers un raccourci."""
    keys = {
        user32.MapVirtualKeyW(code, MAPVK_VSC_TO_VK_EX)
        for src, dst in mapping.pairs
        if src != dst
        for code in (src, dst)
        if code
    }
    affected = []
    for binding in bindings:
        _, key = spec_to_win32(binding.spec)
        if key in keys or any(MODIFIER_VKS[mod] & keys for mod in binding.spec.modifiers):
            affected.append(binding.action_id)
    return affected


class Win32HotkeyBackend(HotkeyBackend):
    """Le même thread possède la file Win32, les réservations et leurs reprises."""

    backend_name = "win32"

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._refresh = threading.Event()
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._results: dict[str, str] = {}
        self._details: dict[str, object] = {}
        self._reason: str | None = "inactive"
        self._previous_map: KeyboardMap | None = None
        self._map_changed = False

    def start(self, bindings: list[HotkeyBinding]) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32HotkeyBackend ne fonctionne que sous Windows.")
        if not bindings:
            return
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("Écoute Win32 déjà active.")
        self._previous_map = None
        self._map_changed = False
        self._ready.clear()
        self._refresh.clear()
        self._stop_event.clear()
        self._publish({}, {}, "timeout")
        self._thread = threading.Thread(
            target=self._run, args=(list(bindings),), name="vcam-win32-hotkeys", daemon=True
        )
        self._thread.start()
        # Une réponse tardive ne doit pas lancer un deuxième écouteur.
        self._ready.wait(timeout=1.0)

    def _publish(
        self, results: dict[str, str], details: dict[str, object], reason: str | None
    ) -> None:
        with self._lock:
            if self._stop_event.is_set():
                return
            self._results = results
            self._details = details
            self._reason = reason

    def snapshot(self) -> tuple[tuple[dict[str, str], str | None], dict[str, object]]:
        with self._lock:
            return (self._results.copy(), self._reason), self._details.copy()

    def registration_status(self) -> tuple[dict[str, str], str | None]:
        return self.snapshot()[0]

    def request_refresh(self) -> None:
        """Demande explicite de recréer les réservations, même celles confirmées."""
        self._refresh.set()

    def _run(self, bindings: list[HotkeyBinding]) -> None:
        while not self._stop_event.is_set():
            try:
                self._run_message_loop(ctypes.windll.user32, bindings)
            except Exception:
                logger.warning(
                    "Écoute Windows interrompue, nouvelle tentative dans %.1f s.", RETRY_SECONDS
                )
            finally:
                self._publish({}, {}, "inactive")
                self._ready.set()
            if self._refresh.is_set():
                self._refresh.clear()
            else:
                self._stop_event.wait(RETRY_SECONDS)

    def _run_message_loop(self, user32: Any, bindings: list[HotkeyBinding]) -> None:
        # ctypes.wintypes.MSG peut omettre le DWORD réservé lPrivate (Windows 32 bits).
        class Message(wintypes.MSG):
            _fields_ = [("reserved", wintypes.DWORD)]

        msg = Message()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        registered: dict[int, HotkeyBinding] = {}
        combinations = [spec_to_win32(b.spec) for b in bindings]
        deadline = 0.0
        try:
            while not self._stop_event.is_set():
                if self._refresh.is_set():
                    return
                if time.monotonic() >= deadline:
                    for idx, (mods, vk) in enumerate(combinations, 1):
                        if self._stop_event.is_set():
                            return
                        if idx in registered:
                            continue  # jamais de fenêtre de perte pour les touches déjà acquises
                        if user32.RegisterHotKey(None, idx, mods, vk):
                            registered[idx] = bindings[idx - 1]
                    results = {
                        b.action_id: "confirmed" if idx in registered else "refused"
                        for idx, b in enumerate(bindings, 1)
                    }
                    # Aucune écriture dans le registre. Une erreur de diagnostic
                    # ne doit ni libérer les raccourcis ni perturber la diffusion.
                    try:
                        mapping = read_keyboard_map()
                        affected = _affected_actions(user32, mapping, bindings)
                    except Exception:
                        mapping, affected = KeyboardMap("unavailable"), []
                    if mapping.state != "unavailable":
                        if self._previous_map is not None and mapping != self._previous_map:
                            self._map_changed = True
                        self._previous_map = mapping
                    details = {
                        "scancode_map": mapping.state,
                        "map_changed": self._map_changed,
                        "possibly_affected": affected,
                        "retry_seconds": RETRY_SECONDS,
                    }
                    self._publish(results, details, None)
                    self._ready.set()
                    deadline = time.monotonic() + RETRY_SECONDS

                # Réveil immédiat à la frappe, même lorsque tous les raccourcis
                # ont été refusés au premier passage. Arrêt borné sans PostThreadMessage.
                delay = max(1, min(500, int((deadline - time.monotonic()) * 1000)))
                rc = user32.MsgWaitForMultipleObjectsEx(
                    0, None, delay, QS_ALLINPUT, MWMO_INPUTAVAILABLE
                )
                if rc in (-1, 0xFFFFFFFF):
                    raise OSError("Attente Win32 interrompue.")
                for _ in range(32):  # laisse aussi avancer le délai en cas de rafale
                    if (
                        self._stop_event.is_set()
                        or self._refresh.is_set()
                        or not user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE)
                    ):
                        break
                    if msg.message == WM_QUIT:
                        return
                    if msg.message != WM_HOTKEY:
                        continue
                    binding = registered.get(int(msg.wParam))
                    if binding is not None:
                        threading.Thread(
                            target=binding.callback,
                            name=f"vcam-hk-{binding.action_id}",
                            daemon=True,
                        ).start()
        finally:
            self._publish({}, {}, "inactive")
            for idx in registered:
                try:
                    user32.UnregisterHotKey(None, idx)
                except OSError:
                    logger.warning("Échec de la libération Win32.")

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            self._results = {}
            self._details = {}
            self._reason = "inactive"
        thread = self._thread
        if thread is not None and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=1.5)
