"""Source vidéo en boucle (MP4, MKV, WebM, MOV, AVI, GIF animé) à cadence réelle."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageSequence

from vcam.engine.normalizer import FrameNormalizer
from vcam.sources.base import SourceError, VideoSource


class VideoFileSource(VideoSource):
    """Lit une vidéo ou un GIF animé en boucle fluide au FPS natif sans fuite mémoire."""

    source_type = "video"

    def __init__(
        self,
        path: str | Path,
        normalizer: FrameNormalizer,
        *,
        loop: bool = True,
        flip_horizontal: bool = False,
        default_fps: float = 30.0,
    ) -> None:
        self.path = Path(path).expanduser().resolve()
        super().__init__(name=self.path.name, flip_horizontal=flip_horizontal)
        self.normalizer = normalizer
        self.loop = loop
        self.default_fps = default_fps

        # Mode OpenCV (MP4, MKV, WebM, AVI, MOV...)
        self._cap: cv2.VideoCapture | None = None
        self._native_fps: float = default_fps
        self._frame_interval: float = 1.0 / default_fps
        self._next_frame_at: float = 0.0
        self._last_frame: np.ndarray | None = None
        self._frames_decoded: int = 0
        self._loop_count: int = 0

        # Mode GIF animé (Pillow) — utilisé si .gif pour respecter les durées par frame
        self._gif_frames: list[tuple[np.ndarray, float]] | None = None
        self._gif_index: int = 0

    def _open_gif(self) -> bool:
        if self.path.suffix.lower() != ".gif":
            return False
        try:
            frames: list[tuple[np.ndarray, float]] = []
            with Image.open(self.path) as img:
                for pil_frame in ImageSequence.Iterator(img):
                    duration_ms = float(pil_frame.info.get("duration", 100) or 100)
                    duration_s = max(0.02, duration_ms / 1000.0)
                    rgb = pil_frame.convert("RGB")
                    bgr = cv2.cvtColor(np.asarray(rgb, dtype=np.uint8), cv2.COLOR_RGB2BGR)
                    norm = self.normalizer.normalize(
                        bgr,
                        flip_horizontal=self.flip_horizontal,
                        copy=True,
                    )
                    frames.append((norm, duration_s))
            if not frames:
                return False
            self._gif_frames = frames
            self._gif_index = 0
            self._native_fps = round(1.0 / (sum(d for _, d in frames) / len(frames)), 2)
            self._last_frame = frames[0][0]
            self._next_frame_at = 0.0
            return True
        except Exception:
            return False

    def _open_cv_capture(self) -> cv2.VideoCapture:
        cap = cv2.VideoCapture(str(self.path))
        if not cap.isOpened():
            cap.release()
            raise SourceError(f"Impossible d'ouvrir le fichier vidéo : {self.path}")
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not math.isfinite(raw_fps) or raw_fps < 1.0 or raw_fps > 240.0:
            raw_fps = self.default_fps
        self._native_fps = raw_fps
        self._frame_interval = 1.0 / self._native_fps
        return cap

    def open(self) -> None:
        if not self.path.exists():
            raise SourceError(f"Fichier vidéo introuvable : {self.path}")

        self.close()
        if self._open_gif():
            self._is_open = True
            return

        self._cap = self._open_cv_capture()
        ok, frame = self._cap.read()
        if not ok or frame is None:
            self.close()
            raise SourceError(f"La vidéo ne contient aucune frame lisible : {self.path}")
        self._last_frame = self.normalizer.normalize(
            frame,
            flip_horizontal=self.flip_horizontal,
            copy=True,
        )
        self._frames_decoded = 1
        self._next_frame_at = 0.0
        self._is_open = True

    def _read_next_cv_frame(self) -> np.ndarray | None:
        assert self._cap is not None
        ok, frame = self._cap.read()
        if ok and frame is not None:
            self._frames_decoded += 1
            return frame

        if not self.loop:
            return None

        # Fin de vidéo : tentative de rembobinage rapide (zéro réallocation)
        self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = self._cap.read()
        if ok and frame is not None:
            self._loop_count += 1
            self._frames_decoded += 1
            return frame

        # Fallback robuste : certains conteneurs/codecs ne supportent pas le seek à 0
        self._cap.release()
        self._cap = self._open_cv_capture()
        ok, frame = self._cap.read()
        if ok and frame is not None:
            self._loop_count += 1
            self._frames_decoded += 1
            return frame
        return None

    def read(self, now: float) -> np.ndarray | None:
        if not self._is_open:
            self.open()

        # Branche GIF animé
        if self._gif_frames is not None:
            if self._next_frame_at == 0.0:
                frame, duration = self._gif_frames[0]
                self._next_frame_at = now + duration
                self._last_frame = frame
                return frame
            if now >= self._next_frame_at:
                next_idx = self._gif_index + 1
                if next_idx >= len(self._gif_frames):
                    if self.loop:
                        next_idx = 0
                        self._loop_count += 1
                    else:
                        next_idx = len(self._gif_frames) - 1
                self._gif_index = next_idx
                frame, duration = self._gif_frames[self._gif_index]
                self._next_frame_at = now + duration
                self._last_frame = frame
            return self._last_frame

        # Branche OpenCV cadencée sur le temps monotone (évite lecture trop rapide/lente)
        if self._next_frame_at == 0.0:
            self._next_frame_at = now + self._frame_interval
            return self._last_frame

        if now < self._next_frame_at:
            return self._last_frame

        # Si on a pris du retard (ex. pause CPU), saute les frames intermédiaires (max 4)
        steps = int((now - self._next_frame_at) // self._frame_interval) + 1
        steps = min(steps, 4)
        raw_frame: np.ndarray | None = None
        for _ in range(steps):
            raw_frame = self._read_next_cv_frame()
            if raw_frame is None:
                break

        if raw_frame is not None:
            self._last_frame = self.normalizer.normalize(
                raw_frame,
                flip_horizontal=self.flip_horizontal,
                copy=True,
            )

        # Recale proprement sans dérive cumulative
        self._next_frame_at += steps * self._frame_interval
        if now - self._next_frame_at > self._frame_interval * 2:
            self._next_frame_at = now + self._frame_interval

        return self._last_frame

    def set_flip(self, flip: bool) -> None:
        if flip == self.flip_horizontal:
            return
        super().set_flip(flip)
        if self._gif_frames is not None:
            self._gif_frames = [
                (cv2.flip(f, 1), dur) for f, dur in self._gif_frames
            ]
            self._last_frame = self._gif_frames[self._gif_index][0]
        elif self._last_frame is not None:
            self._last_frame = cv2.flip(self._last_frame, 1)

    def close(self) -> None:
        self._is_open = False
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
        self._gif_frames = None
        self._last_frame = None
        self._next_frame_at = 0.0

    def info(self) -> dict[str, Any]:
        base = super().info()
        base.update(
            {
                "path": str(self.path),
                "loop": self.loop,
                "native_fps": round(self._native_fps, 2),
                "loops_completed": self._loop_count,
            }
        )
        return base
