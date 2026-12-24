"""Tests des sources vidéo : vidéo MP4 en boucle, GIF animé, image fixe, écran Pause."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from vcam.engine.normalizer import FrameNormalizer
from vcam.sources import ImageSource, SolidSource, VideoFileSource


def _create_synthetic_video(path: Path, *, num_frames: int = 12, fps: float = 12.0) -> None:
    """Crée une vraie vidéo MP4/AVI de test avec couleurs distinctes par frame."""
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (160, 120))
    assert writer.isOpened(), "OpenCV VideoWriter indisponible"
    for i in range(num_frames):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:, :] = (int((i * 20) % 250), 80, 200)
        writer.write(frame)
    writer.release()


def _create_synthetic_gif(path: Path) -> None:
    frames = [
        Image.new("RGB", (64, 48), color=(255, 0, 0)),
        Image.new("RGB", (64, 48), color=(0, 255, 0)),
        Image.new("RGB", (64, 48), color=(0, 0, 255)),
    ]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=50, loop=0)


def test_solid_source_renders_utf8_pause_screen() -> None:
    src = SolidSource(320, 180, text="PAUSE RÉUNION")
    src.open()
    frame = src.read(0.0)
    assert frame is not None
    assert frame.shape == (180, 320, 3)
    assert frame.flags.c_contiguous
    src.close()


def test_image_source_caches_and_flips(tmp_path: Path) -> None:
    img_path = tmp_path / "diapo_été.png"
    pil = Image.new("RGB", (100, 60), color=(20, 40, 60))
    for x in range(50):
        for y in range(60):
            pil.putpixel((x, y), (250, 10, 10))
    pil.save(img_path)

    norm = FrameNormalizer(160, 120, fit_mode="stretch")
    src = ImageSource(img_path, norm)
    src.open()
    f1 = src.read(0.0)
    assert f1 is not None
    assert f1.shape == (120, 160, 3)
    # Gauche rouge (BGR -> (10, 10, 250))
    assert int(f1[60, 20, 2]) > 200
    assert int(f1[60, 140, 2]) < 100

    src.set_flip(True)
    f2 = src.read(0.1)
    assert f2 is not None
    assert int(f2[60, 140, 2]) > 200
    src.close()


def test_video_source_loops_seamlessly_with_native_fps_pacing(tmp_path: Path) -> None:
    vid_path = tmp_path / "boucle.avi"
    _create_synthetic_video(vid_path, num_frames=6, fps=10.0)  # 0.1s par frame

    norm = FrameNormalizer(160, 120, fit_mode="fit")
    src = VideoFileSource(vid_path, norm, loop=True)
    src.open()

    t = 100.0
    # Simule 2.5 secondes de lecture à pas de 0.05 s -> doit boucler au moins 3 fois
    frames_seen = 0
    for step in range(50):
        frame = src.read(t + step * 0.05)
        assert frame is not None
        assert frame.shape == (120, 160, 3)
        assert frame.flags.c_contiguous
        frames_seen += 1

    assert frames_seen == 50
    assert src.info()["loops_completed"] >= 3
    src.close()


def test_gif_source_loops_smoothly(tmp_path: Path) -> None:
    gif_path = tmp_path / "loop.gif"
    _create_synthetic_gif(gif_path)

    norm = FrameNormalizer(160, 120, fit_mode="stretch")
    src = VideoFileSource(gif_path, norm, loop=True)
    src.open()

    t = 10.0
    f0 = src.read(t)
    f1 = src.read(t + 0.06)
    f2 = src.read(t + 0.12)
    f3 = src.read(t + 0.18)  # retour frame 0 (boucle 1)

    assert f0 is not None and f1 is not None and f2 is not None and f3 is not None
    # Rouge -> Vert -> Bleu -> Rouge (en BGR)
    assert int(f0[60, 80, 2]) > 200
    assert int(f1[60, 80, 1]) > 200
    assert int(f2[60, 80, 0]) > 200
    assert int(f3[60, 80, 2]) > 200
    assert src.info()["loops_completed"] >= 1
    src.close()
