"""Commandes Windows accessibles sans clavier ni serveur supplémentaire."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("vcam.tray")


def _build_icon(actions: dict[str, Callable[[], None]]) -> Any:
    import pystray
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 63, 63), 14, fill="#1260CC")
    draw.rounded_rectangle((8, 17, 40, 47), 5, fill="white")
    draw.polygon([(43, 26), (56, 18), (56, 46), (43, 38)], fill="white")
    labels = {
        "toggle": "Basculer caméra / contenu",
        "real_cam": "Caméra réelle",
        "content": "Contenu",
        "black": "Pause (écran noir)",
        "rebind": "Réenregistrer les raccourcis",
        "stop": "Arrêter VCam",
    }
    # Aucune action par défaut au clic gauche pour éviter une activation accidentelle.
    menu = pystray.Menu(*(pystray.MenuItem(labels[key], fn) for key, fn in actions.items()))
    return pystray.Icon("vcam-switch", image, "VCam Switch • clic droit", menu)


class WindowsTray:
    def __init__(self) -> None:
        self.state = "starting"
        self._icon: Any = None
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, actions: dict[str, Callable[[], None]]) -> None:
        self._thread = threading.Thread(
            target=self._run, args=(actions,), name="vcam-tray", daemon=True
        )
        try:
            self._thread.start()
        except RuntimeError:
            self.state = "unavailable"

    def _run(self, actions: dict[str, Callable[[], None]]) -> None:
        try:
            self._icon = _build_icon(actions)
            if not self._closed.is_set():
                self._icon.run(setup=self._show)
        except Exception:
            logger.warning("Menu Windows indisponible. Utilisez vcam toggle.", exc_info=True)
        finally:
            self.state = "disabled" if self._closed.is_set() else "unavailable"

    def _show(self, icon: Any) -> None:
        if self._closed.is_set():
            icon.stop()
            return
        try:
            icon.visible = True
            self.state = "ready"
        except Exception:
            self.state = "unavailable"
            logger.warning("Échec de l'affichage du menu Windows.", exc_info=True)
            icon.stop()

    def stop(self) -> None:
        self._closed.set()
        try:
            if self._icon is not None:
                self._icon.stop()
        except Exception:
            logger.warning("Échec de fermeture du menu Windows.", exc_info=True)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
