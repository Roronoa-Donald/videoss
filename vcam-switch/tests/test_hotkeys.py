"""Tests du parseur de raccourcis, des mappings Win32/XDG/evdev et du HotkeyManager."""

from __future__ import annotations

import pytest

from vcam.config import HotkeysConfig
from vcam.hotkeys import HotkeyManager, parse_hotkey
from vcam.hotkeys.evdev_hotkey import spec_to_evdev_keyname
from vcam.hotkeys.win32_hotkey import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, spec_to_win32


def test_parse_hotkey_canonical_and_conversions() -> None:
    spec = parse_hotkey("Alt + Ctrl + 4")
    assert spec.canonical == "ctrl+alt+4"
    assert spec.to_pynput_format() == "<ctrl>+<alt>+4"
    assert spec.to_xdg_trigger() == "<Control><Alt>4"
    assert spec_to_evdev_keyname(spec) == "KEY_4"

    mods, vk = spec_to_win32(spec)
    assert mods == (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT)
    assert vk == ord("4")


def test_parse_hotkey_function_keys_and_errors() -> None:
    spec = parse_hotkey("ctrl+shift+F9")
    assert spec.canonical == "ctrl+shift+f9"
    assert spec.to_pynput_format() == "<ctrl>+<shift>+<f9>"
    assert spec.to_xdg_trigger() == "<Control><Shift>F9"
    assert spec_to_evdev_keyname(spec) == "KEY_F9"
    _, vk = spec_to_win32(spec)
    assert vk == 0x78  # VK_F9

    with pytest.raises(ValueError):
        parse_hotkey("ctrl+alt")  # pas de touche principale
    with pytest.raises(ValueError):
        parse_hotkey("ctrl+touche_inconnue")


def test_hotkey_manager_graceful_none_mode() -> None:
    mgr = HotkeyManager(HotkeysConfig(backend="none"))
    used = mgr.start({"toggle": ("Basculer", lambda: None)})
    assert used == "none"
    mgr.stop()
