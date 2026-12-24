"""Source capture d'écran adaptative (DXCam Win, MSS X11/Mac, PipeWire Wayland)."""

from __future__ import annotations

import os
import sys
from typing import Any

import cv2
import numpy as np

from vcam.engine.normalizer import FrameNormalizer
from vcam.sources.base import SourceError, VideoSource


class ScreenSource(VideoSource):
    """Capture un moniteur en continu selon l'OS (extras optionnels)."""

    source_type = "screen"

    def __init__(
        self,
        normalizer: FrameNormalizer,
        *,
        monitor: int = 1,
        flip_horizontal: bool = False,
    ) -> None:
        super().__init__(name=f"Écran #{monitor}", flip_horizontal=flip_horizontal)
        self.normalizer = normalizer
        self.monitor = int(monitor)
        self._backend: str = ""
        self._mss: Any = None
        self._mss_monitor: dict[str, int] | None = None
        self._dxcam: Any = None
        self._pw_session: Any = None
        self._pw_stream: Any = None
        self._last_frame: np.ndarray | None = None

    def open(self) -> None:
        if self._is_open:
            return

        # 1. Windows : DXcam en priorité (Desktop Duplication API), fallback mss
        if sys.platform == "win32":
            try:
                import dxcam

                cam = dxcam.create(output_idx=max(0, self.monitor - 1), output_color="BGR")
                if cam is not None:
                    self._dxcam = cam
                    self._backend = "dxcam"
                    self._is_open = True
                    return
            except Exception:
                pass

        # 2. Linux Wayland : pipewire-capture (xdg-desktop-portal ScreenCast)
        is_wayland = sys.platform.startswith("linux") and (
            bool(os.environ.get("WAYLAND_DISPLAY"))
            or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        )
        if is_wayland:
            try:
                from pipewire_capture import CaptureStream, PortalCapture, is_available

                if is_available():
                    session = PortalCapture().select_window()
                    if session is None:
                        raise SourceError("Sélection d'écran Wayland annulée par l'utilisateur.")
                    stream = CaptureStream(
                        session.fd,
                        session.node_id,
                        session.width,
                        session.height,
                        capture_interval=0.0,
                    )
                    stream.start()
                    self._pw_session = session
                    self._pw_stream = stream
                    self._backend = "pipewire"
                    self._is_open = True
                    return
            except ImportError as exc:
                raise SourceError(
                    "Capture d'écran sous Wayland : installez `pipewire-capture` "
                    "(ou utilisez une vidéo/image, ou le mode `--obs`)."
                ) from exc

        # 3. Universel (Windows fallback, Linux X11, macOS) : mss
        try:
            import mss
        except ImportError as exc:
            raise SourceError(
                "Le module `mss` est requis pour la capture d'écran. "
                "Installez-le avec : `pip install 'vcam-switch[screen]'`."
            ) from exc

        sct = mss.mss()
        idx = self.monitor if 0 <= self.monitor < len(sct.monitors) else 1
        if idx >= len(sct.monitors):
            sct.close()
            raise SourceError("Aucun moniteur détecté par mss.")
        self._mss = sct
        self._mss_monitor = sct.monitors[idx]
        self._backend = "mss"
        self._is_open = True

    def read(self, now: float) -> np.ndarray | None:
        if not self._is_open:
            self.open()

        if self._backend == "dxcam" and self._dxcam is not None:
            frame = self._dxcam.grab()
            if frame is not None:
                self._last_frame = self.normalizer.normalize(
                    frame,
                    flip_horizontal=self.flip_horizontal,
                    copy=True,
                )
            return self._last_frame

        if self._backend == "pipewire" and self._pw_stream is not None:
            frame = self._pw_stream.get_frame()
            if frame is not None:
                self._last_frame = self.normalizer.normalize(
                    frame,
                    flip_horizontal=self.flip_horizontal,
                    copy=True,
                )
            return self._last_frame

        if self._backend == "mss" and self._mss is not None and self._mss_monitor is not None:
            shot = self._mss.grab(self._mss_monitor)
            bgra = np.asarray(shot, dtype=np.uint8)
            bgr = cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)
            self._last_frame = self.normalizer.normalize(
                bgr,
                flip_horizontal=self.flip_horizontal,
                copy=False,
            )
            return self._last_frame

        return self._last_frame

    def close(self) -> None:
        self._is_open = False
        if self._mss is not None:
            try:
                self._mss.close()
            except Exception:
                pass
            self._mss = None
        if self._dxcam is not None:
            try:
                self._dxcam.release()
            except Exception:
                pass
            self._dxcam = None
        if self._pw_stream is not None:
            try:
                self._pw_stream.stop()
            except Exception:
                pass
            self._pw_stream = None
        if self._pw_session is not None:
            try:
                self._pw_session.close()
            except Exception:
                pass
            self._pw_session = None
        self._last_frame = None

    def info(self) -> dict[str, Any]:
        base = super().info()
        base.update({"monitor": self.monitor, "screen_backend": self._backend})
        return base
