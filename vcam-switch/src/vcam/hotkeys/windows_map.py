"""Read-only Scancode Map diagnostics. A registry value is not the live layout."""

from __future__ import annotations

import struct
from dataclasses import dataclass

KEY_PATH = r"SYSTEM\CurrentControlSet\Control\Keyboard Layout"


@dataclass(frozen=True)
class KeyboardMap:
    state: str
    pairs: tuple[tuple[int, int], ...] = ()  # (source, destination)

    def describe(self) -> str:
        return {
            "absent": "Aucune valeur Scancode Map détectée.",
            "present": "Scancode Map présente. Des touches peuvent être modifiées après redémarrage.",
            "invalid": "Format de Scancode Map non reconnu.",
            "unavailable": "Lecture de Scancode Map impossible.",
        }[self.state]


def parse_map(data: bytes) -> KeyboardMap:
    invalid = KeyboardMap("invalid")
    if len(data) < 16 or data[:8] != bytes(8) or data[-4:] != bytes(4):
        return invalid
    count = struct.unpack_from("<I", data, 8)[0]  # inclut la sentinelle
    if count < 1 or len(data) != 12 + count * 4:
        return invalid
    pairs = tuple((src, dst) for dst, src in struct.iter_unpack("<HH", data[12:-4]))
    if any(not src for src, _ in pairs):
        return invalid
    return KeyboardMap("present", pairs)


def read_keyboard_map() -> KeyboardMap:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY_PATH, 0, winreg.KEY_QUERY_VALUE) as key:
            data, kind = winreg.QueryValueEx(key, "Scancode Map")
        if kind != winreg.REG_BINARY or not isinstance(data, bytes):
            return KeyboardMap("invalid")
        return parse_map(data)
    except FileNotFoundError:
        return KeyboardMap("absent")
    except (ImportError, OSError):
        return KeyboardMap("unavailable")
