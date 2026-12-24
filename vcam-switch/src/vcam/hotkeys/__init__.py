"""Gestion des raccourcis clavier globaux multiplateformes."""

from __future__ import annotations

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding, HotkeySpec, parse_hotkey
from vcam.hotkeys.manager import HotkeyManager

__all__ = [
    "HotkeyBackend",
    "HotkeyBinding",
    "HotkeyManager",
    "HotkeySpec",
    "parse_hotkey",
]
