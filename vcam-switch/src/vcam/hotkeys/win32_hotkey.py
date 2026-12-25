"""Backend natif Windows via Win32 RegisterHotKey (ctypes, zéro admin, zéro hook clavier)."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from ctypes import wintypes

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding, HotkeySpec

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


class Win32HotkeyBackend(HotkeyBackend):
    """Enregistre les raccourcis auprès de Windows via user32.RegisterHotKey."""

    backend_name = "win32"

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._start_error: Exception | None = None
        self._registered: dict[int, HotkeyBinding] = {}
        self._registration_results: dict[str, str] = {}
        self._registration_active = False
        self._ready_timed_out = False

    def start(self, bindings: list[HotkeyBinding]) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32HotkeyBackend ne fonctionne que sous Windows.")
        if not bindings:
            return
        self._ready.clear()
        self._stop_event.clear()
        self._start_error = None
        self._registration_results = {}
        self._registration_active = False
        self._ready_timed_out = False
        self._thread = threading.Thread(
            target=self._run_message_loop,
            args=(list(bindings),),
            name="vcam-win32-hotkeys",
            daemon=True,
        )
        self._thread.start()
        self._ready_timed_out = not self._ready.wait(timeout=3.0)
        if self._start_error is not None:
            raise self._start_error

    def _run_message_loop(self, bindings: list[HotkeyBinding]) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        # Crée la file de messages du thread avant l'enregistrement
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        registered_ids: list[int] = []
        try:
            for idx, binding in enumerate(bindings, start=1):
                mods, vk = spec_to_win32(binding.spec)
                ok = user32.RegisterHotKey(None, idx, mods, vk)
                self._registration_results = {
                    **self._registration_results,
                    binding.action_id: "confirmed" if ok else "refused",
                }
                if ok:
                    self._registered[idx] = binding
                    registered_ids.append(idx)
                else:
                    logger.warning(
                        "Enregistrement du raccourci Windows '%s' refusé.",
                        binding.spec.canonical,
                    )
            if not registered_ids:
                self._start_error = RuntimeError(
                    "Aucun raccourci Windows n'a pu être enregistré."
                )
                return
            self._registration_active = True
        finally:
            self._ready.set()

        try:
            while not self._stop_event.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:  # 0 = WM_QUIT, -1 = erreur
                    break
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    binding = self._registered.get(hk_id)
                    if binding is not None:
                        threading.Thread(
                            target=binding.callback,
                            name=f"vcam-hk-{binding.action_id}",
                            daemon=True,
                        ).start()
        finally:
            self._registration_active = False
            for hk_id in registered_ids:
                try:
                    user32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass
            self._registered.clear()

    def registration_status(self) -> tuple[dict[str, str], str | None]:
        can_confirm = (
            self._registration_active
            and self._ready.is_set()
            and not self._stop_event.is_set()
        )
        snapshot = self._registration_results
        results = {
            action: state if state == "refused" or can_confirm else "unverified"
            for action, state in snapshot.items()
        }
        reason = None
        if self._ready_timed_out and not self._ready.is_set():
            reason = "timeout"
        elif not can_confirm and "confirmed" in snapshot.values():
            reason = "inactive"
        return results, reason

    def stop(self) -> None:
        self._registration_active = False
        self._stop_event.set()
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = 0
