"""Backend Linux Wayland/X11 sans root via evdev (nécessite groupe `input`)."""

from __future__ import annotations

import logging
import selectors
import sys
import threading

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding, HotkeySpec

logger = logging.getLogger("vcam.hotkeys.evdev")

EVDEV_MOD_GROUPS: dict[str, set[str]] = {
    "ctrl": {"KEY_LEFTCTRL", "KEY_RIGHTCTRL"},
    "alt": {"KEY_LEFTALT", "KEY_RIGHTALT"},
    "shift": {"KEY_LEFTSHIFT", "KEY_RIGHTSHIFT"},
    "super": {"KEY_LEFTMETA", "KEY_RIGHTMETA"},
}

EVDEV_SPECIAL_KEYS: dict[str, str] = {
    "space": "KEY_SPACE",
    "tab": "KEY_TAB",
    "enter": "KEY_ENTER",
    "esc": "KEY_ESC",
    "backspace": "KEY_BACKSPACE",
    "delete": "KEY_DELETE",
    "up": "KEY_UP",
    "down": "KEY_DOWN",
    "left": "KEY_LEFT",
    "right": "KEY_RIGHT",
    "home": "KEY_HOME",
    "end": "KEY_END",
    "pageup": "KEY_PAGEUP",
    "pagedown": "KEY_PAGEDOWN",
}
for _i in range(1, 13):
    EVDEV_SPECIAL_KEYS[f"f{_i}"] = f"KEY_F{_i}"


def spec_to_evdev_keyname(spec: HotkeySpec) -> str:
    key = spec.key.lower()
    if key in EVDEV_SPECIAL_KEYS:
        return EVDEV_SPECIAL_KEYS[key]
    if len(key) == 1 and key.isalnum():
        return f"KEY_{key.upper()}"
    raise ValueError(f"Touche evdev non supportée : '{spec.key}'.")


class EvdevHotkeyBackend(HotkeyBackend):
    """Lit les événements clavier matériels /dev/input/event* (Wayland & X11, non-root via groupe input)."""

    backend_name = "evdev"

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._devices: list = []

    def start(self, bindings: list[HotkeyBinding]) -> None:
        if not sys.platform.startswith("linux"):
            raise RuntimeError("EvdevHotkeyBackend est réservé à Linux.")
        if not bindings:
            return
        try:
            import evdev
            from evdev import ecodes
        except ImportError as exc:
            raise RuntimeError(
                "Module `evdev` non installé (`pip install 'vcam-switch[wayland]'`)."
            ) from exc

        keyboards = []
        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
                if ecodes.EV_KEY in caps:
                    key_codes = set(caps[ecodes.EV_KEY])
                    # Retient les claviers complets (contiennent KEY_A et KEY_LEFTCTRL)
                    if ecodes.KEY_A in key_codes and ecodes.KEY_LEFTCTRL in key_codes:
                        keyboards.append(dev)
                    else:
                        dev.close()
                else:
                    dev.close()
            except OSError:
                continue

        if not keyboards:
            raise RuntimeError(
                "Aucun clavier lisible dans /dev/input/event*. "
                "Ajoutez votre utilisateur au groupe `input` (`sudo usermod -aG input $USER`) puis reconnectez-vous."
            )

        self._devices = keyboards
        compiled: list[tuple[frozenset[str], int, HotkeyBinding]] = []
        for binding in bindings:
            keyname = spec_to_evdev_keyname(binding.spec)
            code = getattr(ecodes, keyname, None)
            if code is None:
                continue
            compiled.append((binding.spec.modifiers, int(code), binding))

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            args=(compiled,),
            name="vcam-evdev-hotkeys",
            daemon=True,
        )
        self._thread.start()

    def _loop(self, compiled: list[tuple[frozenset[str], int, HotkeyBinding]]) -> None:
        from evdev import ecodes

        mod_code_to_name: dict[int, str] = {}
        for mod_name, key_names in EVDEV_MOD_GROUPS.items():
            for kn in key_names:
                code = getattr(ecodes, kn, None)
                if code is not None:
                    mod_code_to_name[int(code)] = mod_name

        pressed_mod_codes: set[int] = set()
        selector = selectors.DefaultSelector()
        for dev in self._devices:
            try:
                selector.register(dev, selectors.EVENT_READ)
            except Exception:
                pass

        try:
            while not self._stop_event.is_set():
                events = selector.select(timeout=0.25)
                for key, _ in events:
                    dev = key.fileobj
                    try:
                        for event in dev.read():
                            if event.type != ecodes.EV_KEY:
                                continue
                            code = int(event.code)
                            val = int(event.value)  # 0=up, 1=down, 2=repeat

                            if code in mod_code_to_name:
                                if val == 0:
                                    pressed_mod_codes.discard(code)
                                else:
                                    pressed_mod_codes.add(code)
                                continue

                            # Déclenchement uniquement sur front montant (val == 1, pas de répétition)
                            if val != 1:
                                continue

                            active_mods = frozenset(mod_code_to_name[c] for c in pressed_mod_codes)
                            for req_mods, req_code, binding in compiled:
                                if code == req_code and active_mods == req_mods:
                                    threading.Thread(
                                        target=binding.callback,
                                        name=f"vcam-hk-{binding.action_id}",
                                        daemon=True,
                                    ).start()
                    except OSError:
                        try:
                            selector.unregister(dev)
                        except Exception:
                            pass
        finally:
            selector.close()
            for dev in self._devices:
                try:
                    dev.close()
                except Exception:
                    pass
            self._devices = []

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
