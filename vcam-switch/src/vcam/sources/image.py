"""Source image fixe (PNG, JPG, WebP, BMP) pré-normalisée en cache RAM."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from vcam.engine.normalizer import FrameNormalizer
from vcam.sources.base import SourceError, VideoSource


class ImageSource(VideoSource):
    """Charge une image une seule fois et renvoie le buffer pré-normalisé à coût CPU ~0%."""

    source_type = "image"

    def __init__(
        self,
        path: str | Path,
        normalizer: FrameNormalizer,
        *,
        flip_horizontal: bool = False,
    ) -> None:
        self.path = Path(path).expanduser().resolve()
        super().__init__(name=self.path.name, flip_horizontal=flip_horizontal)
        self.normalizer = normalizer
        self._raw_bgr: np.ndarray | None = None
        self._cached: np.ndarray | None = None

    def _load_image(self) -> np.ndarray:
        if not self.path.exists():
            raise SourceError(f"Fichier image introuvable : {self.path}")
        # Utilise Pillow en premier pour supporter chemins Unicode Windows + WebP + RGBA
        try:
            with Image.open(self.path) as pil_img:
                rgb = pil_img.convert("RGB")
                arr = np.asarray(rgb, dtype=np.uint8)
                return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        except Exception:
            # Fallback OpenCV via buffer numpy (compatible chemins Unicode Windows)
            data = np.fromfile(str(self.path), dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is None:
                raise SourceError(f"Impossible de décoder l'image : {self.path}")
            return img

    def _rebuild_cache(self) -> None:
        if self._raw_bgr is not None:
            self._cached = self.normalizer.normalize(
                self._raw_bgr,
                flip_horizontal=self.flip_horizontal,
                copy=True,
            )

    def open(self) -> None:
        self._raw_bgr = self._load_image()
        self._rebuild_cache()
        self._is_open = True

    def set_flip(self, flip: bool) -> None:
        if flip != self.flip_horizontal:
            super().set_flip(flip)
            self._rebuild_cache()

    def read(self, now: float) -> np.ndarray | None:
        if not self._is_open:
            self.open()
        return self._cached

    def close(self) -> None:
        self._is_open = False
        self._raw_bgr = None
        self._cached = None

    def info(self) -> dict[str, Any]:
        base = super().info()
        base["path"] = str(self.path)
        return base
