"""Sortie caméra virtuelle simulée en mémoire (tests CI et mode --dummy sans pilote)."""

from __future__ import annotations

import threading
import time

import numpy as np

from vcam.output.base import OutputSinkError, VirtualCamSink


class DummyVirtualCamSink(VirtualCamSink):
    """Simule pyvirtualcam avec vérification stricte des frames et régulation FPS."""

    def __init__(
        self,
        width: int,
        height: int,
        fps: float,
        *,
        fast_mode: bool = False,
        device_label: str = "Dummy Virtual Camera",
    ) -> None:
        super().__init__(width=width, height=height, fps=fps)
        self.fast_mode = fast_mode
        self._device_label = device_label
        self._is_open = False
        self._frames_sent = 0
        self._lock = threading.Lock()
        self._last_frame: np.ndarray | None = None
        self._next_deadline = 0.0
        self._fps_window_start = 0.0
        self._fps_window_frames = 0
        self._measured_fps = 0.0

    def open(self) -> None:
        self._is_open = True
        now = time.monotonic()
        self._next_deadline = now
        self._fps_window_start = now
        self._fps_window_frames = 0

    @property
    def device_name(self) -> str:
        return self._device_label

    @property
    def backend_name(self) -> str:
        return "dummy"

    @property
    def native_fmt(self) -> str:
        return "BGR"

    @property
    def current_fps(self) -> float:
        return self._measured_fps

    @property
    def frames_sent(self) -> int:
        return self._frames_sent

    @property
    def last_frame(self) -> np.ndarray | None:
        with self._lock:
            return None if self._last_frame is None else self._last_frame.copy()

    def send(self, frame: np.ndarray) -> None:
        if not self._is_open:
            raise OutputSinkError("DummyVirtualCamSink n'est pas ouvert.")
        expected = (self.height, self.width, 3)
        if frame.shape != expected:
            raise OutputSinkError(
                f"Dimensions de frame invalides : {frame.shape}, attendu {expected}."
            )
        if frame.dtype != np.uint8:
            raise OutputSinkError(f"dtype invalide : {frame.dtype}, attendu uint8.")
        if not frame.flags.c_contiguous:
            raise OutputSinkError("La frame envoyée doit être C-contiguë.")

        with self._lock:
            self._last_frame = frame.copy()
            self._frames_sent += 1

        self._fps_window_frames += 1
        now = time.monotonic()
        elapsed = now - self._fps_window_start
        if elapsed >= 0.5:
            self._measured_fps = self._fps_window_frames / elapsed
            self._fps_window_start = now
            self._fps_window_frames = 0

    def sleep_until_next_frame(self) -> None:
        if self.fast_mode:
            time.sleep(0.001)
            return
        interval = 1.0 / max(1.0, self.fps)
        self._next_deadline += interval
        now = time.monotonic()
        remaining = self._next_deadline - now
        if remaining > 0:
            time.sleep(remaining)
        else:
            # Évite l'accumulation de retard
            self._next_deadline = now

    def close(self) -> None:
        self._is_open = False
