"""Tests du normaliseur de frames (fit, cover, stretch, flip, canaux, contiguïté)."""

from __future__ import annotations

import numpy as np

from vcam.engine.normalizer import FrameNormalizer


def test_normalizer_fit_letterbox_preserves_aspect_ratio() -> None:
    norm = FrameNormalizer(320, 180, fit_mode="fit")
    # Image carrée 100x100 blanche -> doit laisser des bandes noires à gauche et à droite
    src = np.full((100, 100, 3), 255, dtype=np.uint8)
    out = norm.normalize(src)

    assert out.shape == (180, 320, 3)
    assert out.dtype == np.uint8
    assert out.flags.c_contiguous
    # Bords gauche/droite noirs, centre blanc
    assert tuple(out[90, 5]) == (0, 0, 0)
    assert tuple(out[90, 315]) == (0, 0, 0)
    assert tuple(out[90, 160]) == (255, 255, 255)


def test_normalizer_cover_fills_entire_canvas() -> None:
    norm = FrameNormalizer(320, 180, fit_mode="cover")
    src = np.full((200, 200, 3), (10, 120, 240), dtype=np.uint8)
    out = norm.normalize(src)

    assert out.shape == (180, 320, 3)
    assert tuple(out[0, 0]) == (10, 120, 240)
    assert tuple(out[179, 319]) == (10, 120, 240)


def test_normalizer_handles_grayscale_bgra_and_flip() -> None:
    norm = FrameNormalizer(160, 120, fit_mode="stretch")

    gray = np.full((60, 80), 128, dtype=np.uint8)
    out_gray = norm.normalize(gray, copy=True)
    assert out_gray.shape == (120, 160, 3)
    assert int(out_gray[60, 80, 0]) == 128

    bgra = np.zeros((120, 160, 4), dtype=np.uint8)
    bgra[:, :80] = (0, 0, 255, 255)  # moitié gauche rouge
    out_flip = norm.normalize(bgra, flip_horizontal=True, copy=True)
    assert out_flip.shape == (120, 160, 3)
    # Après flip horizontal, la moitié droite doit être rouge
    assert tuple(out_flip[60, 120]) == (0, 0, 255)
    assert tuple(out_flip[60, 20]) == (0, 0, 0)
