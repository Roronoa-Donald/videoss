"""Adaptateur pyvirtualcam multiplateforme (OBS, Unity Capture, v4l2loopback)."""

from __future__ import annotations

import sys

import numpy as np

from vcam.output.base import OutputSinkError, VirtualCamSink


class PyVirtualCamSink(VirtualCamSink):
    """Envoie des frames BGR vers pyvirtualcam (conversion SIMD libyuv interne)."""

    def __init__(
        self,
        width: int,
        height: int,
        fps: float,
        *,
        backend: str = "auto",
        device: str = "auto",
    ) -> None:
        super().__init__(width=width, height=height, fps=fps)
        self._requested_backend = None if backend in ("", "auto") else backend
        self._requested_device = None if device in ("", "auto") else device
        self._cam = None

    def open(self) -> None:
        try:
            import pyvirtualcam
        except ImportError as exc:
            raise OutputSinkError(
                "Le module `pyvirtualcam` n'est pas installé (`pip install pyvirtualcam`)."
            ) from exc

        kwargs: dict[str, object] = {
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "fmt": pyvirtualcam.PixelFormat.BGR,
        }
        if self._requested_backend:
            kwargs["backend"] = self._requested_backend
        if self._requested_device:
            kwargs["device"] = self._requested_device

        try:
            self._cam = pyvirtualcam.Camera(**kwargs)
        except Exception as exc:
            hint = self._platform_hint()
            raise OutputSinkError(
                f"Impossible d'ouvrir la caméra virtuelle ({exc}).\n{hint}"
            ) from exc

    @staticmethod
    def _platform_hint() -> str:
        if sys.platform == "win32":
            return (
                "Conseil Windows : exécutez `scripts/setup-windows-driver.ps1` pour installer "
                "Unity Capture (sans OBS) ou vérifiez que le pilote OBS Virtual Camera est enregistré "
                "(OBS Studio doit être fermé si vous utilisez son pilote)."
            )
        if sys.platform.startswith("linux"):
            return (
                "Conseil Linux : chargez v4l2loopback avec `bash scripts/setup-linux-v4l2.sh` "
                "(avec exclusive_caps=1) et vérifiez `vcam doctor`."
            )
        if sys.platform == "darwin":
            return (
                "Conseil macOS : installez OBS 30+, cliquez Démarrer puis Arrêter la caméra virtuelle une fois, "
                "puis fermez OBS."
            )
        return "Lancez `vcam doctor` pour diagnostiquer votre pilote de caméra virtuelle."

    @property
    def device_name(self) -> str:
        return str(self._cam.device) if self._cam is not None else (self._requested_device or "inconnu")

    @property
    def backend_name(self) -> str:
        return str(self._cam.backend) if self._cam is not None else (self._requested_backend or "auto")

    @property
    def native_fmt(self) -> str:
        if self._cam is None or self._cam.native_fmt is None:
            return "unknown"
        return str(self._cam.native_fmt)

    @property
    def current_fps(self) -> float:
        return float(self._cam.current_fps) if self._cam is not None else 0.0

    @property
    def frames_sent(self) -> int:
        return int(self._cam.frames_sent) if self._cam is not None else 0

    def send(self, frame: np.ndarray) -> None:
        if self._cam is None:
            raise OutputSinkError("La caméra virtuelle n'est pas ouverte.")
        if not frame.flags.c_contiguous:
            frame = np.ascontiguousarray(frame)
        self._cam.send(frame)

    def sleep_until_next_frame(self) -> None:
        if self._cam is not None:
            self._cam.sleep_until_next_frame()

    def close(self) -> None:
        if self._cam is not None:
            try:
                self._cam.close()
            except Exception:
                pass
            self._cam = None
