"""Tests du pipeline temps réel, du mode Cold asynchrone et de la stabilité des bascules."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PIL import Image

from vcam.config import AppConfig
from vcam.engine import StandalonePipeline
from vcam.output import DummyVirtualCamSink
from vcam.sources import SolidSource, SourceError, VideoSource


class MockWebcamSource(VideoSource):
    """Simule une webcam physique avec délai d'ouverture réaliste (Mode Cold) et compteur LED."""

    source_type = "webcam"

    def __init__(
        self,
        width: int,
        height: int,
        *,
        open_delay: float = 0.08,
        fail_open: bool = False,
    ) -> None:
        super().__init__(name="Mock Physical Webcam")
        self.width = width
        self.height = height
        self.open_delay = open_delay
        self.fail_open = fail_open
        self.open_count = 0
        self.close_count = 0
        self._frame = np.full((height, width, 3), (30, 220, 40), dtype=np.uint8)  # vert

    def open(self) -> None:
        time.sleep(self.open_delay)
        if self.fail_open:
            raise SourceError("Webcam simulée occupée par Zoom.")
        self.open_count += 1
        self._is_open = True

    def read(self, now: float) -> np.ndarray | None:
        return self._frame if self._is_open else None

    def close(self) -> None:
        if self._is_open:
            self.close_count += 1
        self._is_open = False


def test_cold_mode_led_off_on_start_and_nonblocking_switch() -> None:
    cfg = AppConfig()
    cfg.general.width = 160
    cfg.general.height = 120
    cfg.general.fps = 30.0
    cfg.webcam.keep_open = False  # Mode Cold

    sink = DummyVirtualCamSink(160, 120, 30.0, fast_mode=True)
    content = SolidSource(160, 120, color_bgr=(200, 40, 20), text="", name="Contenu Bleu")
    webcam = MockWebcamSource(160, 120, open_delay=0.12)

    events: list[tuple[str, str]] = []
    pipe = StandalonePipeline(
        cfg,
        sink=sink,
        content_source=content,
        webcam_source=webcam,
        on_event=lambda t, b: events.append((t, b)),
    )
    pipe.start(initial_slot="content")
    try:
        # 1. En mode Cold au démarrage, la webcam physique reste FERMÉE (LED OFF)
        time.sleep(0.05)
        assert not webcam.is_open
        assert webcam.open_count == 0
        frames_before = sink.frames_sent
        assert frames_before > 5

        # 2. Bascule Contenu -> Webcam : non bloquante (le flux continue pendant l'ouverture)
        t0 = time.monotonic()
        st = pipe.toggle()
        call_duration = time.monotonic() - t0
        assert call_duration < 0.08  # Retour quasi immédiat malgré 120 ms d'ouverture
        assert st["pending_slot"] == "real"

        # Pendant les 120 ms d'ouverture, la caméra virtuelle continue d'envoyer des frames
        time.sleep(0.04)
        assert sink.frames_sent > frames_before

        # Après ouverture, la webcam physique est active et envoie ses frames vertes
        deadline = time.monotonic() + 1.0
        while pipe.status()["active_slot"] != "real" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert pipe.status()["active_slot"] == "real"
        assert webcam.is_open
        assert webcam.open_count == 1
        time.sleep(0.04)
        last = sink.last_frame
        assert last is not None and tuple(last[60, 80]) == (30, 220, 40)

        # 3. Retour vers Contenu : libère IMMÉDIATEMENT la webcam (LED OFF)
        pipe.toggle()
        assert pipe.status()["active_slot"] == "content"
        assert not webcam.is_open
        assert webcam.close_count == 1
    finally:
        pipe.stop()


def test_cold_mode_rapid_double_tap_cancels_cleanly_without_leaking_webcam() -> None:
    cfg = AppConfig()
    cfg.general.width = 160
    cfg.general.height = 120
    cfg.webcam.keep_open = False

    sink = DummyVirtualCamSink(160, 120, 30.0, fast_mode=True)
    content = SolidSource(160, 120, color_bgr=(10, 10, 200), text="")
    webcam = MockWebcamSource(160, 120, open_delay=0.15)

    pipe = StandalonePipeline(cfg, sink=sink, content_source=content, webcam_source=webcam)
    pipe.start(initial_slot="content")
    try:
        pipe.toggle()  # demande ouverture webcam (prend 150ms)
        time.sleep(0.02)
        pipe.toggle()  # annule aussitôt avant fin d'ouverture !
        time.sleep(0.22)  # attend fin du thread d'ouverture annulé

        # La webcam ne doit PAS rester ouverte et le slot reste sur "content"
        assert pipe.status()["active_slot"] == "content"
        assert not webcam.is_open
    finally:
        pipe.stop()


def test_webcam_error_does_not_crash_stream() -> None:
    cfg = AppConfig()
    cfg.general.width = 160
    cfg.general.height = 120
    cfg.webcam.keep_open = False

    sink = DummyVirtualCamSink(160, 120, 30.0, fast_mode=True)
    content = SolidSource(160, 120, color_bgr=(50, 50, 50), text="")
    webcam = MockWebcamSource(160, 120, open_delay=0.03, fail_open=True)

    pipe = StandalonePipeline(cfg, sink=sink, content_source=content, webcam_source=webcam)
    pipe.start(initial_slot="content")
    try:
        pipe.switch("real")
        time.sleep(0.12)
        st = pipe.status()
        assert st["running"] is True
        assert st["active_slot"] == "content"
        assert st["last_error"] and "occupée" in st["last_error"]
        assert sink.frames_sent > 5
    finally:
        pipe.stop()


def test_hot_swap_content_file_mid_stream(tmp_path: Path) -> None:
    img_path = tmp_path / "new_slide.png"
    Image.new("RGB", (80, 60), color=(255, 200, 0)).save(img_path)

    cfg = AppConfig()
    cfg.general.width = 160
    cfg.general.height = 120
    sink = DummyVirtualCamSink(160, 120, 30.0, fast_mode=True)
    content = SolidSource(160, 120, color_bgr=(0, 0, 0), text="")
    webcam = MockWebcamSource(160, 120, open_delay=0.01)

    pipe = StandalonePipeline(cfg, sink=sink, content_source=content, webcam_source=webcam)
    pipe.start(initial_slot="content")
    try:
        pipe.switch("content", target=str(img_path))
        time.sleep(0.05)
        st = pipe.status()
        assert st["active_source"]["name"] == "new_slide.png"
        frame = sink.last_frame
        assert frame is not None
        # RGB (255, 200, 0) -> BGR (0, 200, 255) au centre
        assert tuple(frame[60, 80]) == (0, 200, 255)
    finally:
        pipe.stop()
