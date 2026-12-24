"""Normalisation temps réel des frames sur un buffer NumPy pré-alloué (BGR C-contigu)."""

from __future__ import annotations

import cv2
import numpy as np


class FrameNormalizer:
    """Redimensionne et normalise toute image vers (height, width, 3) BGR uint8 sans fuite RAM."""

    def __init__(self, width: int, height: int, fit_mode: str = "fit") -> None:
        if width < 2 or height < 2:
            raise ValueError("Dimensions invalides pour FrameNormalizer.")
        if fit_mode not in ("fit", "cover", "stretch"):
            raise ValueError(f"fit_mode inconnu : {fit_mode}")
        self.width = int(width)
        self.height = int(height)
        self.fit_mode = fit_mode
        # Buffer réutilisable pour éviter des allocations NumPy répétées à 30 FPS
        self._canvas = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        self._last_fit_box: tuple[int, int, int, int] | None = None

    @staticmethod
    def _ensure_bgr(frame: np.ndarray) -> np.ndarray:
        if frame.ndim == 2:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        if frame.ndim == 3:
            channels = frame.shape[2]
            if channels == 3:
                return frame
            if channels == 4:
                return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
            if channels == 1:
                return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        raise ValueError(f"Format de frame non supporté : shape={frame.shape}")

    def normalize(
        self,
        frame: np.ndarray,
        *,
        flip_horizontal: bool = False,
        copy: bool = False,
    ) -> np.ndarray:
        """Retourne un tableau (H, W, 3) BGR uint8 C-contigu prêt pour pyvirtualcam."""
        if frame.dtype != np.uint8:
            frame = np.clip(frame, 0, 255).astype(np.uint8)
        bgr = self._ensure_bgr(frame)
        src_h, src_w = bgr.shape[:2]
        dst_w, dst_h = self.width, self.height

        # Chemin rapide : dimensions déjà exactes
        if src_w == dst_w and src_h == dst_h:
            if flip_horizontal:
                cv2.flip(bgr, 1, dst=self._canvas)
                return self._canvas.copy() if copy else self._canvas
            if copy:
                return np.ascontiguousarray(bgr).copy()
            if bgr.flags.c_contiguous:
                return bgr
            np.copyto(self._canvas, bgr)
            return self._canvas

        if self.fit_mode == "stretch":
            interp = cv2.INTER_AREA if (src_w > dst_w or src_h > dst_h) else cv2.INTER_LINEAR
            resized = cv2.resize(bgr, (dst_w, dst_h), interpolation=interp)
            if flip_horizontal:
                cv2.flip(resized, 1, dst=self._canvas)
                return self._canvas.copy() if copy else self._canvas
            np.copyto(self._canvas, resized)
            self._last_fit_box = (0, 0, dst_w, dst_h)
            return self._canvas.copy() if copy else self._canvas

        if self.fit_mode == "cover":
            scale = max(dst_w / src_w, dst_h / src_h)
            crop_w = max(1, int(round(dst_w / scale)))
            crop_h = max(1, int(round(dst_h / scale)))
            x0 = max(0, (src_w - crop_w) // 2)
            y0 = max(0, (src_h - crop_h) // 2)
            cropped = bgr[y0 : y0 + crop_h, x0 : x0 + crop_w]
            interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
            resized = cv2.resize(cropped, (dst_w, dst_h), interpolation=interp)
            if flip_horizontal:
                cv2.flip(resized, 1, dst=self._canvas)
                return self._canvas.copy() if copy else self._canvas
            np.copyto(self._canvas, resized)
            self._last_fit_box = (0, 0, dst_w, dst_h)
            return self._canvas.copy() if copy else self._canvas

        # Mode "fit" (letterbox / pillarbox sans déformation)
        scale = min(dst_w / src_w, dst_h / src_h)
        new_w = max(1, min(dst_w, int(round(src_w * scale))))
        new_h = max(1, min(dst_h, int(round(src_h * scale))))
        off_x = (dst_w - new_w) // 2
        off_y = (dst_h - new_h) // 2
        box = (off_x, off_y, new_w, new_h)

        # N'efface le fond noir que si la géométrie a changé (gain CPU en flux continu)
        if self._last_fit_box != box:
            self._canvas.fill(0)
            self._last_fit_box = box

        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(bgr, (new_w, new_h), interpolation=interp)
        if flip_horizontal:
            resized = cv2.flip(resized, 1)
        self._canvas[off_y : off_y + new_h, off_x : off_x + new_w] = resized
        return self._canvas.copy() if copy else self._canvas
