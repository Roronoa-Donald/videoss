"""Tests sans modification du registre, injection clavier ou webcam physique."""

from __future__ import annotations

import ctypes
import queue
import struct
import sys
import threading
import time
from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from vcam import daemon, windows_tray
from vcam.cli import app
from vcam.config import AppConfig, HotkeysConfig
from vcam.engine import StandalonePipeline
from vcam.hotkeys import HotkeyManager, parse_hotkey
from vcam.hotkeys import manager, win32_hotkey as win
from vcam.hotkeys.windows_map import KEY_PATH, KeyboardMap, parse_map, read_keyboard_map
from vcam.ipc import send_command
from vcam.output import DummyVirtualCamSink
from vcam.sources import SolidSource


def eventually(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail(f"Condition non atteinte après {timeout}s")
        time.sleep(0.005)


class User32:
    """Modèle de file Win32. Une combinaison réservée le reste jusqu'à libération."""

    def __init__(self):
        self.refused = set()
        self.reserved = {}
        self.attempts = Counter()
        self.events = queue.Queue()
        self.history = []
        self.failed_wait = False

    def RegisterHotKey(self, hwnd, idx, mods, vk):
        self.history.append(threading.get_ident())
        self.attempts[vk] += 1
        if vk in self.refused or idx in self.reserved:
            return False
        self.reserved[idx] = vk
        return True

    def UnregisterHotKey(self, hwnd, idx):
        self.history.append(threading.get_ident())
        return self.reserved.pop(idx, None) is not None

    def MapVirtualKeyW(self, code, kind):
        assert kind == 3
        return {0x05: ord("4"), 0xE01D: 0xA3, 0x43: 0x78}.get(code, 0)

    def MsgWaitForMultipleObjectsEx(self, count, handles, delay, mask, flags):
        if self.failed_wait:
            self.failed_wait = False
            return -1
        if self.events.empty():
            time.sleep(min(0.005, delay / 1000))
        return 0 if not self.events.empty() else 258

    def PeekMessageW(self, ptr, hwnd, first, last, remove):
        if not remove or self.events.empty():
            return False
        event, idx = self.events.get_nowait()
        ptr._obj.message = event
        ptr._obj.wParam = idx
        return True


@pytest.fixture
def windows(monkeypatch):
    api = User32()
    for module in (win, manager, daemon):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        win, "ctypes", SimpleNamespace(windll=SimpleNamespace(user32=api), byref=ctypes.byref)
    )
    monkeypatch.setattr(win, "RETRY_SECONDS", 0.04)
    monkeypatch.setattr(win, "read_keyboard_map", lambda: KeyboardMap("absent"))
    return api


def test_partial_conflict_backup_then_recovery(windows):
    windows.refused = {ord("4")}
    hits = []
    mgr = HotkeyManager(HotkeysConfig())
    try:
        assert mgr.start({"toggle": ("switch", lambda: hits.append(1))}) == "win32"
        assert mgr.summary()["bindings"] == {"toggle_backup": "shift+f9"}
        assert mgr.summary()["binding_states"]["toggle"]["state"] == "refused"
        windows.events.put((win.WM_HOTKEY, 1))  # refusé, doit rester sans effet
        windows.events.put((win.WM_HOTKEY, 2))
        eventually(lambda: len(hits) == 1)
        eventually(lambda: windows.attempts[ord("4")] >= 2)
        windows.refused.clear()
        eventually(lambda: mgr.summary()["bindings"].get("toggle") == "ctrl+alt+4")
        assert windows.attempts[0x78] == 1
        windows.events.put((win.WM_HOTKEY, 1))
        eventually(lambda: len(hits) == 2)
    finally:
        mgr.stop()
    assert not windows.reserved
    assert len(set(windows.history)) == 1
    assert not mgr.summary()["bindings"]


def test_keyboard_map_is_read_only(monkeypatch):
    registry = MagicMock()
    registry.REG_BINARY = 3
    raw = struct.pack("<IIIHHHHI", 0, 0, 3, 0, 5, 0x43, 0xE01D, 0)
    registry.QueryValueEx.return_value = (raw, 3)
    monkeypatch.setitem(sys.modules, "winreg", registry)
    assert read_keyboard_map() == KeyboardMap("present", ((5, 0), (0xE01D, 0x43)))
    registry.OpenKey.assert_called_once_with(
        registry.HKEY_LOCAL_MACHINE, KEY_PATH, 0, registry.KEY_QUERY_VALUE
    )
    registry.QueryValueEx.assert_called_once_with(
        registry.OpenKey.return_value.__enter__.return_value, "Scancode Map"
    )
    assert not registry.SetValueEx.called and not registry.DeleteValue.called
    registry.QueryValueEx.return_value = (raw, 1)
    assert read_keyboard_map().state == "invalid"
    registry.QueryValueEx.side_effect = PermissionError
    assert read_keyboard_map().state == "unavailable"
    registry.QueryValueEx.side_effect = FileNotFoundError
    assert read_keyboard_map().state == "absent"


@pytest.mark.parametrize(
    "raw",
    [b"", bytes(16), bytes(8) + b"\x02" + bytes(7), b"x" * 20, struct.pack("<IIII", 0, 0, 1, 123)],
)
def test_malformed_map_is_not_reported_as_absent(raw):
    assert parse_map(raw).state == "invalid"


def test_map_changes_never_fire_a_switch_or_drop_healthy_bindings(windows, monkeypatch):
    action = MagicMock()
    mgr = HotkeyManager(HotkeysConfig())
    try:
        mgr.start({"toggle": ("switch", action)})
        assert mgr.summary()["scancode_map"] == "absent"
        monkeypatch.setattr(win, "read_keyboard_map", lambda: KeyboardMap("present", ((5, 0),)))
        eventually(lambda: mgr.summary().get("map_changed"))
        assert mgr.summary()["possibly_affected"] == ["toggle"]
        monkeypatch.setattr(
            win, "read_keyboard_map", lambda: KeyboardMap("present", ((0xE01D, 0x43),))
        )
        eventually(lambda: mgr.summary().get("possibly_affected") == ["toggle", "toggle_backup"])
        monkeypatch.setattr(win, "read_keyboard_map", MagicMock(side_effect=PermissionError))
        eventually(lambda: mgr.summary().get("scancode_map") == "unavailable")
        assert len(mgr.summary()["bindings"]) == 2
        assert sum(windows.attempts.values()) == 2
        action.assert_not_called()
    finally:
        mgr.stop()


def test_rebind_and_message_loop_restart(windows):
    mgr = HotkeyManager(HotkeysConfig(toggle_backup=""))
    try:
        mgr.start({"toggle": ("switch", lambda: None)})
        mgr.request_refresh()
        eventually(lambda: windows.attempts[ord("4")] == 2)
        windows.failed_wait = True
        eventually(lambda: windows.attempts[ord("4")] == 3)
        assert mgr.summary()["bindings"] == {"toggle": "ctrl+alt+4"}
    finally:
        mgr.stop()
    assert not windows.reserved


def test_disabled_or_duplicate_backup_cannot_replace_an_action(windows):
    mgr = HotkeyManager(HotkeysConfig(real_cam="F9+Shift", black="ß"))
    calls = {name: (name, lambda: None) for name in ("toggle", "black", "real_cam")}
    try:
        mgr.start(calls)
        states = mgr.summary()["binding_states"]
        assert states["real_cam"]["state"] == "confirmed"
        assert states["toggle_backup"]["state"] == "invalid"
        assert states["black"]["state"] == "invalid"
        assert windows.attempts[0x78] == 1
    finally:
        mgr.stop()
    mgr = HotkeyManager(HotkeysConfig(toggle=""))
    assert mgr.start({"toggle": calls["toggle"]}) == "none"
    assert not windows.reserved


class TrayIcon:
    def __init__(self, actions):
        self.actions = actions
        self.closed = threading.Event()

    def run(self, setup):
        setup(self)
        self.closed.wait(timeout=5)

    def stop(self):
        self.closed.set()


def test_stream_and_mouse_and_tcp_survive_total_refusal(windows, tmp_path, monkeypatch):
    monkeypatch.setenv("VCAM_RUNTIME_DIR", str(tmp_path))
    icons = []

    def build(actions):
        icons.append(TrayIcon(actions))
        return icons[-1]

    monkeypatch.setattr(windows_tray, "_build_icon", build)
    windows.refused = {ord(k) for k in "4120"} | {0x78}
    cfg = AppConfig()
    cfg.general.notifications = False
    cfg.general.width, cfg.general.height = 160, 120
    sink = DummyVirtualCamSink(160, 120, 30)
    pipe = StandalonePipeline(
        cfg,
        sink=sink,
        content_source=SolidSource(160, 120, text="Video"),
        webcam_source=SolidSource(160, 120, text="Camera"),
    )
    service = daemon.VCamDaemon(cfg, controller=pipe, force_tcp_ipc=True)
    try:
        service.start()
        eventually(lambda: service.status()["windows_tray"] == "ready")
        assert not send_command("status")["hotkeys"]["bindings"]
        eventually(lambda: sink.frames_sent >= 4)
        assert windows.attempts[ord("4")] >= 2
        start = sink.frames_sent
        menu = icons[0].actions
        menu["toggle"]()
        eventually(lambda: send_command("status")["active_slot"] == "real")
        menu["black"]()
        assert not send_command("status")["webcam_open"]
        assert send_command("switch", {"slot": "content"})["active_slot"] == "content"
        assert CliRunner().invoke(app, ["toggle"]).exit_code == 0
        eventually(lambda: pipe.status()["active_slot"] == "real")
        menu["content"]()
        assert not pipe.status()["webcam_open"]
        assert CliRunner().invoke(app, ["rebind"]).exit_code == 0
        windows.refused.clear()
        eventually(lambda: len(service.hotkeys.summary()["bindings"]) == 5)
        eventually(lambda: sink.frames_sent >= start + 4)
        assert pipe.is_running
    finally:
        service.stop()
    assert not windows.reserved
    assert icons[0].closed.is_set()
    assert not pipe.is_running


def test_no_hotkeys_does_not_require_tray_or_registry(windows, tmp_path, monkeypatch):
    monkeypatch.setenv("VCAM_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(windows_tray, "_build_icon", MagicMock(side_effect=ImportError))
    controller = MagicMock()
    controller.status.side_effect = dict
    controller.toggle.return_value = {}
    service = daemon.VCamDaemon(
        AppConfig(), controller=controller, enable_hotkeys=False, force_tcp_ipc=True
    )
    try:
        service.start()
        eventually(lambda: service.status()["windows_tray"] == "unavailable")
        assert not windows.attempts
        send_command("toggle")
        controller.toggle.assert_called_once()
        assert CliRunner().invoke(app, ["rebind"]).exit_code != 0
    finally:
        service.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Nécessite un bureau Windows")
def test_native_windows_releases_and_recovers_real_reservation():
    """Deux threads réservent la même combinaison. Aucun appui n'est synthétisé."""
    user32 = ctypes.windll.user32
    key = "ctrl+alt+shift+f8"
    mods, vk = win.spec_to_win32(parse_hotkey(key))
    mgr = HotkeyManager(HotkeysConfig(toggle=key, toggle_backup=""))
    held = user32.RegisterHotKey(None, 902, mods, vk)
    assert held, "La combinaison du test Windows est déjà occupée ou indisponible"
    try:
        mgr.start({"toggle": ("switch", lambda: None)})
        assert mgr.summary()["binding_states"]["toggle"]["state"] == "refused"
        assert user32.UnregisterHotKey(None, 902)
        held = False
        eventually(lambda: mgr.summary()["bindings"].get("toggle") == key, timeout=6)
    finally:
        if held:
            user32.UnregisterHotKey(None, 902)
        mgr.stop()
    assert user32.RegisterHotKey(None, 902, mods, vk)
    assert user32.UnregisterHotKey(None, 902)


def test_control_menu_has_no_default_camera_activation(monkeypatch):
    # pystray est une dépendance Windows. Test de ses vrais éléments, sans afficher d'icône.
    if sys.platform != "win32":
        monkeypatch.setenv("PYSTRAY_BACKEND", "dummy")
        pytest.importorskip("pystray")
    clicked = []
    icon = windows_tray._build_icon({"toggle": lambda: clicked.append("toggle")})
    items = list(icon.menu)
    assert len(items) == 1
    assert not items[0].default
    assert clicked == []
    items[0](icon)
    assert clicked == ["toggle"]


def test_shutdown_while_registration_is_pending(windows, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original = windows.RegisterHotKey

    def slow_register(*args):
        entered.set()
        release.wait(2)
        return original(*args)

    monkeypatch.setattr(windows, "RegisterHotKey", slow_register)
    mgr = HotkeyManager(HotkeysConfig())
    try:
        mgr.start({"toggle": ("switch", lambda: None)})
        assert entered.is_set()
        assert not mgr.summary()["bindings"]
        assert "délai dépassé" in mgr.summary()["warning"]
        threading.Timer(0.02, release.set).start()
        mgr.stop()
        assert not windows.reserved
        assert not mgr.summary()["bindings"]
    finally:
        release.set()
        mgr.stop()
