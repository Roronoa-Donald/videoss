"""Parseur unifié et interface commune pour les raccourcis clavier globaux."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "maj": "shift",
    "super": "super",
    "win": "super",
    "windows": "super",
    "cmd": "super",
    "meta": "super",
}

SPECIAL_KEYS: dict[str, str] = {
    "space": "space",
    "espace": "space",
    "tab": "tab",
    "enter": "enter",
    "return": "enter",
    "esc": "esc",
    "escape": "esc",
    "backspace": "backspace",
    "delete": "delete",
    "del": "delete",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "pageup": "pageup",
    "pagedown": "pagedown",
}
for _i in range(1, 13):
    SPECIAL_KEYS[f"f{_i}"] = f"f{_i}"


@dataclass(frozen=True)
class HotkeySpec:
    """Représentation canonique d'un raccourci (ex: ctrl+alt+4)."""

    modifiers: frozenset[str]
    key: str

    @property
    def canonical(self) -> str:
        order = ("ctrl", "alt", "shift", "super")
        mods = [m for m in order if m in self.modifiers]
        return "+".join([*mods, self.key])

    def to_pynput_format(self) -> str:
        """Convertit vers le format attendu par pynput.keyboard.GlobalHotKeys."""
        mod_map = {
            "ctrl": "<ctrl>",
            "alt": "<alt>",
            "shift": "<shift>",
            "super": "<cmd>",
        }
        order = ("ctrl", "alt", "shift", "super")
        parts = [mod_map[m] for m in order if m in self.modifiers]
        if len(self.key) == 1:
            parts.append(self.key)
        else:
            parts.append(f"<{self.key}>")
        return "+".join(parts)

    def to_xdg_trigger(self) -> str:
        """Convertit vers le format XDG Shortcuts (`<Control><Alt>4`)."""
        mod_map = {
            "ctrl": "<Control>",
            "alt": "<Alt>",
            "shift": "<Shift>",
            "super": "<Super>",
        }
        order = ("ctrl", "alt", "shift", "super")
        prefix = "".join(mod_map[m] for m in order if m in self.modifiers)
        key_name = self.key.upper() if self.key.startswith("f") and self.key[1:].isdigit() else self.key
        return f"{prefix}{key_name}"


def parse_hotkey(raw: str) -> HotkeySpec:
    """Analyse une chaîne comme 'Ctrl+Alt+4' en HotkeySpec validé."""
    cleaned = raw.strip().lower()
    if not cleaned:
        raise ValueError("Raccourci vide.")
    tokens = [t.strip().strip("<>") for t in cleaned.split("+") if t.strip()]
    if not tokens:
        raise ValueError(f"Raccourci invalide : '{raw}'.")

    modifiers: set[str] = set()
    keys: list[str] = []
    for tok in tokens:
        if tok in MODIFIER_ALIASES:
            modifiers.add(MODIFIER_ALIASES[tok])
        elif tok in SPECIAL_KEYS:
            keys.append(SPECIAL_KEYS[tok])
        elif len(tok) == 1 and tok.isalnum():
            keys.append(tok)
        else:
            raise ValueError(f"Touche non reconnue '{tok}' dans le raccourci '{raw}'.")

    if len(keys) != 1:
        raise ValueError(
            f"Le raccourci '{raw}' doit contenir exactement une touche principale (trouvé : {keys})."
        )
    return HotkeySpec(modifiers=frozenset(modifiers), key=keys[0])


@dataclass
class HotkeyBinding:
    action_id: str
    description: str
    spec: HotkeySpec
    callback: Callable[[], None]


class HotkeyBackend(ABC):
    """Interface d'un écouteur de raccourcis clavier globaux."""

    backend_name: str = "none"

    @abstractmethod
    def start(self, bindings: list[HotkeyBinding]) -> None:
        """Démarre l'écoute en arrière-plan."""

    def registration_status(self) -> tuple[dict[str, str], str | None]:
        """Renvoie les résultats observés et un motif d'état, sans sonder le clavier."""
        return {}, None

    @abstractmethod
    def stop(self) -> None:
        """Arrête proprement l'écoute et libère les raccourcis système."""
