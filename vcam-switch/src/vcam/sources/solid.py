"""Source statique unie (écran noir ou carton Pause/BRB) à coût CPU quasi nul."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from vcam.sources.base import VideoSource


class SolidSource(VideoSource):
    """Génère une frame unie (avec texte optionnel centré) mise en cache en RAM."""

    source_type = "black"

    def __init__(
        self,
        width: int,
        height: int,
        *,
        text: str = "PAUSE",
        color_bgr: tuple[int, int, int] = (16, 16, 20),
        name: str = "Écran Pause",
    ) -> None:
        super().__init__(name=name, flip_horizontal=False)
        self.width = int(width)
        self.height = int(height)
        self.text = text
        self.color_bgr = color_bgr
        self._frame: np.ndarray | None = None

    def _render_frame(self) -> np.ndarray:
        frame = np.empty((self.height, self.width, 3), dtype=np.uint8)
        frame[:, :] = self.color_bgr
        label = self.text.strip()
        if not label:
            return frame

        # Rendu propre UTF-8 via Pillow (fallback OpenCV si police indisponible)
        try:
            rgb_color = (self.color_bgr[2], self.color_bgr[1], self.color_bgr[0])
            img = Image.new("RGB", (self.width, self.height), color=rgb_color)
            draw = ImageDraw.Draw(img)
            font_size = max(24, self.height // 12)
            font: ImageFont.FreeTypeFont | ImageFont.ImageFont
            try:
                font = ImageFont.truetype("DejaVuSans-Bold.ttf", size=font_size)
            except OSError:
                try:
                    font = ImageFont.truetype("arial.ttf", size=font_size)
                except OSError:
                    font = ImageFont.load_default()
            bbox = draw.textbbox((0, 0), label, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            tx = (self.width - tw) // 2 - bbox[0]
            ty = (self.height - th) // 2 - bbox[1]
            draw.text((tx, ty), label, fill=(225, 228, 236), font=font)
            rgb_arr = np.asarray(img, dtype=np.uint8)
            return cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)
        except Exception:
            scale = max(0.8, self.height / 480.0)
            thickness = max(2, int(round(scale * 2)))
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
            org = ((self.width - tw) // 2, (self.height + th) // 2)
            cv2.putText(
                frame,
                label,
                org,
                cv2.FONT_HERSHEY_SIMPLEX,
                scale,
                (225, 228, 236),
                thickness,
                cv2.LINE_AA,
            )
            return frame

    def open(self) -> None:
        if self._frame is None:
            self._frame = np.ascontiguousarray(self._render_frame())
        self._is_open = True

    def read(self, now: float) -> np.ndarray | None:
        if not self._is_open:
            self.open()
        return self._frame

    def close(self) -> None:
        self._is_open = False

    def info(self) -> dict[str, Any]:
        base = super().info()
        base["text"] = self.text
        return base
