"""Contrôleur Mode Hybride OBS Studio via OBS WebSocket v5 (`obsws-python`)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from vcam.config import AppConfig
from vcam.engine.pipeline import get_process_rss_mb

logger = logging.getLogger("vcam.obs")


class ObsControllerError(RuntimeError):
    """Erreur de connexion ou d'exécution sur OBS WebSocket v5."""


class ObsModeController:
    """Pilote OBS Studio (Virtual Camera + scènes) avec la même interface que StandalonePipeline."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        client_factory: Callable[..., Any] | None = None,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.on_event = on_event
        self._client_factory = client_factory
        self._lock = threading.RLock()
        self._client: Any = None
        self._running = False
        self._started_at = 0.0
        self._active_slot = "content"
        self._active_scene = cfg.obs.scene_content
        self._available_scenes: list[str] = []
        self._last_error: str | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    def _emit(self, title: str, body: str) -> None:
        if self.on_event is not None:
            try:
                self.on_event(title, body)
            except Exception:
                pass

    def _connect(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory(
                host=self.cfg.obs.host,
                port=self.cfg.obs.port,
                password=self.cfg.obs.password,
                timeout=3,
            )
        try:
            import obsws_python as obs
        except ImportError as exc:
            raise ObsControllerError(
                "Le module `obsws-python` est requis pour le mode `--obs`. "
                "Installez-le avec : `pip install 'vcam-switch[obs]'`."
            ) from exc

        try:
            return obs.ReqClient(
                host=self.cfg.obs.host,
                port=self.cfg.obs.port,
                password=self.cfg.obs.password,
                timeout=3,
            )
        except Exception as exc:
            raise ObsControllerError(
                f"Impossible de se connecter à OBS WebSocket ({self.cfg.obs.host}:{self.cfg.obs.port}) : {exc}.\n"
                "Vérifiez qu'OBS Studio est ouvert et que Outils → Paramètres du serveur WebSocket est activé."
            ) from exc

    def start(self, initial_slot: str = "content") -> None:
        with self._lock:
            self._client = self._connect()
            try:
                scene_list = self._client.get_scene_list()
                self._available_scenes = [
                    str(s.get("sceneName", ""))
                    for s in getattr(scene_list, "scenes", [])
                    if isinstance(s, dict) and s.get("sceneName")
                ]
                current_scene = getattr(scene_list, "current_program_scene_name", "")
                if current_scene:
                    self._active_scene = current_scene

                if self.cfg.obs.auto_start_virtual_cam:
                    vcam_status = self._client.get_virtual_cam_status()
                    if not getattr(vcam_status, "output_active", False):
                        self._client.start_virtual_cam()

                self._running = True
                self._started_at = time.monotonic()
                if initial_slot == "real" and self.cfg.obs.scene_webcam in self._available_scenes:
                    self.switch("real")
                elif initial_slot == "content" and self.cfg.obs.scene_content in self._available_scenes:
                    self.switch("content")
            except Exception as exc:
                self.stop()
                raise ObsControllerError(f"Erreur initialisation OBS : {exc}") from exc

    def switch(self, slot: str, *, target: str | None = None) -> dict[str, Any]:
        with self._lock:
            if self._client is None:
                raise ObsControllerError("Client OBS non connecté.")
            if target:
                scene_name = target
            elif slot == "real":
                scene_name = self.cfg.obs.scene_webcam
            elif slot == "content":
                scene_name = self.cfg.obs.scene_content
            else:
                scene_name = self.cfg.obs.scene_content

            try:
                self._client.set_current_program_scene(scene_name)
            except Exception as exc:
                self._last_error = str(exc)
                raise ObsControllerError(
                    f"Impossible d'activer la scène OBS '{scene_name}' : {exc}. "
                    f"Scènes détectées : {', '.join(self._available_scenes) or 'aucune'}."
                ) from exc

            self._active_slot = slot
            self._active_scene = scene_name
            self._last_error = None
            self._emit("VCam (OBS)", f"Scène active : {scene_name}")
            return self.status()

    def toggle(self) -> dict[str, Any]:
        with self._lock:
            target_slot = "content" if self._active_slot == "real" else "real"
        return self.switch(target_slot)

    def flip(self) -> dict[str, Any]:
        return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            vcam_active = False
            if self._client is not None:
                try:
                    vcam_active = bool(self._client.get_virtual_cam_status().output_active)
                except Exception:
                    pass
            uptime = round(time.monotonic() - self._started_at, 1) if self._started_at else 0.0
            return {
                "mode": "obs",
                "running": self._running,
                "active_slot": self._active_slot,
                "pending_slot": None,
                "active_source": {
                    "type": "obs_scene",
                    "name": self._active_scene,
                    "open": vcam_active,
                    "flip_horizontal": False,
                },
                "webcam_mode": "obs",
                "webcam_open": self._active_slot == "real",
                "output": {
                    "backend": "obs-websocket",
                    "device": "OBS Virtual Camera",
                    "native_fmt": "OBS",
                    "width": self.cfg.general.width,
                    "height": self.cfg.general.height,
                    "target_fps": self.cfg.general.fps,
                    "current_fps": self.cfg.general.fps if vcam_active else 0.0,
                    "frames_sent": 0,
                },
                "obs_virtual_cam_active": vcam_active,
                "obs_scenes": list(self._available_scenes),
                "uptime_s": uptime,
                "rss_mb": get_process_rss_mb(),
                "last_error": self._last_error,
            }

    def stop(self) -> None:
        with self._lock:
            self._running = False
            client = self._client
            self._client = None
            if client is not None:
                try:
                    client.disconnect()
                except Exception:
                    pass
