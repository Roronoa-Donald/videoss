"""Backend de raccourcis globaux via pynput (Linux X11, macOS, fallback Windows)."""

from __future__ import annotations

import logging
import sys
import threading

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding

logger = logging.getLogger("vcam.hotkeys.pynput")


class PynputHotkeyBackend(HotkeyBackend):
    """Écoute les raccourcis globaux avec pynput.keyboard.GlobalHotKeys."""

    backend_name = "pynput"

    def __init__(self) -> None:
        self._listener = None

    def start(self, bindings: list[HotkeyBinding]) -> None:
        if not bindings:
            return
        try:
            from pynput import keyboard
        except ImportError as exc:
            raise RuntimeError("Module `pynput` non installé (`pip install pynput`).") from exc

        mapping = {}
        for binding in bindings:
            cb = binding.callback
            # Exécute le callback sur un thread dédié pour ne jamais bloquer le hook OS
            def _make_runner(fn=cb, action=binding.action_id):
                def _run() -> None:
                    threading.Thread(target=fn, name=f"vcam-hk-{action}", daemon=True).start()
                return _run

            mapping[binding.spec.to_pynput_format()] = _make_runner()

        listener = keyboard.GlobalHotKeys(mapping)
        listener.daemon = True
        listener.start()

        if sys.platform == "darwin" and hasattr(listener, "IS_TRUSTED") and not listener.IS_TRUSTED:
            logger.warning(
                "macOS : autorisation Accessibilité / Surveillance de l'entrée manquante pour les raccourcis globaux."
            )
        self._listener = listener

    def stop(self) -> None:
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
