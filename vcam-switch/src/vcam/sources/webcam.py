"""Source webcam physique optimisée (CAP_DSHOW Win, MJPG, thread lecteur, mode Cold)."""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any

import cv2
import numpy as np

from vcam.devices import CameraDevice, resolve_physical_webcam
from vcam.engine.normalizer import FrameNormalizer
from vcam.sources.base import CameraBusyError, CameraNotFoundError, VideoSource


def _resolve_cv2_backend(capture_backend: str, device: CameraDevice) -> int:
    name = (capture_backend or "auto").strip().lower()
    mapping = {
        "dshow": cv2.CAP_DSHOW,
        "msmf": cv2.CAP_MSMF,
        "v4l2": cv2.CAP_V4L2,
        "avfoundation": cv2.CAP_AVFOUNDATION,
        "any": cv2.CAP_ANY,
    }
    if name in mapping:
        return mapping[name]
    if sys.platform == "win32":
        # DirectShow ouvre la webcam en ~250-400 ms (vs 5-15 s sur CAP_MSMF)
        return cv2.CAP_DSHOW
    if sys.platform.startswith("linux"):
        return cv2.CAP_V4L2
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    return device.backend_id or cv2.CAP_ANY


class WebcamSource(VideoSource):
    """Capture la webcam réelle dans un thread dédié, libérée instantanément en mode Cold."""

    source_type = "webcam"

    def __init__(
        self,
        *,
        device_selector: str = "auto",
        width: int = 1280,
        height: int = 720,
        fps: float = 30.0,
        normalizer: FrameNormalizer,
        capture_backend: str = "auto",
        fourcc: str = "MJPG",
        flip_horizontal: bool = False,
        exclude_output_device: str | None = None,
    ) -> None:
        super().__init__(name="Webcam réelle", flip_horizontal=flip_horizontal)
        self.device_selector = device_selector
        self.req_width = int(width)
        self.req_height = int(height)
        self.req_fps = float(fps)
        self.normalizer = normalizer
        self.capture_backend = capture_backend
        self.fourcc = fourcc
        self.exclude_output_device = exclude_output_device

        self._resolved_device: CameraDevice | None = None
        self._cap: cv2.VideoCapture | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._latest_raw: np.ndarray | None = None
        self._last_error: str | None = None

    def _open_capture_device(self, dev: CameraDevice) -> cv2.VideoCapture:
        backend_id = _resolve_cv2_backend(self.capture_backend, dev)
        if sys.platform == "win32" and backend_id == cv2.CAP_MSMF:
            # Évite la lenteur d'initialisation des transforms matériels MSMF
            os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

        # Sur Linux, ouvrir par chemin /dev/videoN est plus fiable qu'un index entier
        target: int | str = dev.path if (sys.platform.startswith("linux") and dev.path.startswith("/dev/video")) else dev.index

        cap = cv2.VideoCapture(target, backend_id)
        if not cap.isOpened() and backend_id != cv2.CAP_ANY:
            cap.release()
            cap = cv2.VideoCapture(target)
        if not cap.isOpened():
            cap.release()
            raise CameraBusyError(
                f"Impossible d'ouvrir '{dev.name}' ({dev.display_id}). "
                "Vérifiez qu'elle n'est pas déjà utilisée par Zoom/Meet/Teams ou une autre application."
            )

        if self.fourcc and len(self.fourcc) == 4:
            try:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self.fourcc))
            except Exception:
                pass
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.req_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.req_height)
        cap.set(cv2.CAP_PROP_FPS, self.req_fps)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        return cap

    def _reader_loop(self) -> None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            cap = self._cap
            if cap is None:
                break
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                consecutive_failures = 0
                with self._lock:
                    self._latest_raw = frame
                self._ready_event.set()
            else:
                consecutive_failures += 1
                if consecutive_failures > 30:
                    self._last_error = "Perte de signal de la webcam physique."
                    time.sleep(0.05)
                else:
                    time.sleep(0.005)

    def open(self) -> None:
        if self._is_open:
            return
        dev = resolve_physical_webcam(
            self.device_selector,
            exclude_output_device=self.exclude_output_device,
        )
        if dev is None:
            raise CameraNotFoundError(
                f"Aucune webcam physique trouvée (sélecteur='{self.device_selector}'). "
                "Lancez `vcam devices` pour voir les caméras détectées."
            )

        self._resolved_device = dev
        self.name = dev.name
        self._last_error = None
        self._latest_raw = None
        self._stop_event.clear()
        self._ready_event.clear()

        self._cap = self._open_capture_device(dev)

        # Lit une première frame (jusqu'à 2.5 s) pour garantir un basculement propre
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            name="vcam-webcam-reader",
            daemon=True,
        )
        self._reader_thread.start()
        got_first = self._ready_event.wait(timeout=2.5)
        if not got_first:
            self.close()
            raise CameraBusyError(
                f"La webcam '{dev.name}' s'est ouverte mais n'a renvoyé aucune image en 2,5 s "
                "(caméra peut-être verrouillée ou cache physique fermé)."
            )
        self._is_open = True

    def read(self, now: float) -> np.ndarray | None:
        if not self._is_open:
            return None
        with self._lock:
            raw = self._latest_raw
        if raw is None:
            return None
        return self.normalizer.normalize(
            raw,
            flip_horizontal=self.flip_horizontal,
            copy=False,
        )

    def close(self) -> None:
        self._stop_event.set()
        thread = self._reader_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._reader_thread = None

        cap = self._cap
        self._cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

        with self._lock:
            self._latest_raw = None
        self._ready_event.clear()
        self._is_open = False

    def info(self) -> dict[str, Any]:
        base = super().info()
        base.update(
            {
                "selector": self.device_selector,
                "device_id": self._resolved_device.display_id if self._resolved_device else None,
                "last_error": self._last_error,
            }
        )
        return base
