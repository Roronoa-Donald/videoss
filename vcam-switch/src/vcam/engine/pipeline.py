"""Pipeline vidéo temps réel autonome (bascules thread-safe, mode Cold asynchrone, faible RAM)."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from vcam.config import AppConfig
from vcam.engine.normalizer import FrameNormalizer
from vcam.output import VirtualCamSink, build_output_sink
from vcam.sources import (
    SolidSource,
    SourceError,
    VideoSource,
    WebcamSource,
    build_content_source,
)

logger = logging.getLogger("vcam.pipeline")

VALID_SLOTS = ("content", "real", "black")


def get_process_rss_mb() -> float:
    """Mesure la RAM résidente (RSS en Mo) sans dépendance externe (Linux/Windows/macOS)."""
    try:
        if sys.platform.startswith("linux"):
            statm = open("/proc/self/statm", encoding="utf-8").read().split()
            rss_pages = int(statm[1])
            return round((rss_pages * os.sysconf("SC_PAGE_SIZE")) / (1024 * 1024), 1)
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return round(counters.WorkingSetSize / (1024 * 1024), 1)
        if sys.platform == "darwin":
            import resource

            # Sur macOS, ru_maxrss est en octets
            return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024), 1)
    except Exception:
        pass
    return 0.0


class StandalonePipeline:
    """Multiplexeur vidéo Python → Caméra Virtuelle avec support Mode Cold (LED éteinte au repos)."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        sink: VirtualCamSink | None = None,
        content_source: VideoSource | None = None,
        webcam_source: VideoSource | None = None,
        black_source: VideoSource | None = None,
        dummy_output: bool = False,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.on_event = on_event
        self.normalizer = FrameNormalizer(
            width=cfg.general.width,
            height=cfg.general.height,
            fit_mode=cfg.general.fit_mode,
        )
        self.sink = sink if sink is not None else build_output_sink(cfg, dummy=dummy_output)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._loop_thread: threading.Thread | None = None
        self._started_at: float = 0.0

        # Sources par slot
        self._black_source: VideoSource = (
            black_source
            if black_source is not None
            else SolidSource(
                cfg.general.width,
                cfg.general.height,
                text=cfg.content.black_text,
                name="Écran Pause",
            )
        )
        self._content_source: VideoSource = (
            content_source
            if content_source is not None
            else build_content_source(cfg, self.normalizer)
        )
        self._webcam_source: VideoSource = (
            webcam_source
            if webcam_source is not None
            else WebcamSource(
                device_selector=cfg.webcam.device,
                width=cfg.general.width,
                height=cfg.general.height,
                fps=cfg.general.fps,
                normalizer=self.normalizer,
                capture_backend=cfg.webcam.capture_backend,
                fourcc=cfg.webcam.fourcc,
                flip_horizontal=cfg.webcam.flip_horizontal,
                exclude_output_device=cfg.output.device,
            )
        )

        self._active_slot: str = "content"
        self._pending_slot: str | None = None
        self._switch_generation: int = 0
        self._last_error: str | None = None
        self._last_frame: np.ndarray = np.zeros(
            (cfg.general.height, cfg.general.width, 3), dtype=np.uint8
        )
        self._webcam_opener_thread: threading.Thread | None = None

    def _emit(self, title: str, body: str) -> None:
        if self.on_event is not None:
            try:
                self.on_event(title, body)
            except Exception:
                logger.debug("Erreur dans callback on_event", exc_info=True)

    @property
    def is_running(self) -> bool:
        return self._loop_thread is not None and self._loop_thread.is_alive()

    def start(self, initial_slot: str = "content") -> None:
        """Ouvre le sink virtuel, prépare la source initiale et lance la boucle 30 FPS."""
        if initial_slot not in VALID_SLOTS:
            raise ValueError(f"Slot initial invalide : {initial_slot}")

        self._stop_event.clear()
        self.sink.open()

        # Exclut le périphérique virtuel effectivement ouvert par pyvirtualcam
        if isinstance(self._webcam_source, WebcamSource):
            self._webcam_source.exclude_output_device = self.sink.device_name

        try:
            self._black_source.open()
            if initial_slot == "content":
                try:
                    self._content_source.open()
                    self._active_slot = "content"
                except Exception as exc:
                    self._last_error = str(exc)
                    logger.warning("Échec ouverture contenu initial (%s) -> repli écran pause", exc)
                    self._active_slot = "black"
            elif initial_slot == "real":
                self._webcam_source.open()
                self._active_slot = "real"
            else:
                self._active_slot = "black"

            # En mode Warm uniquement, on pré-ouvre la webcam physique au démarrage
            if self.cfg.webcam.keep_open and not self._webcam_source.is_open:
                try:
                    self._webcam_source.open()
                except Exception as exc:
                    self._last_error = str(exc)
                    logger.warning("Mode Warm : impossible de pré-ouvrir la webcam (%s)", exc)

            # Capture une frame de sécurité immédiatement
            initial_frame = self._read_slot_frame(self._active_slot, time.monotonic())
            if initial_frame is not None:
                self._last_frame = initial_frame.copy()
        except Exception:
            self.sink.close()
            raise

        self._started_at = time.monotonic()
        self._loop_thread = threading.Thread(
            target=self._run_loop,
            name="vcam-video-loop",
            daemon=True,
        )
        self._loop_thread.start()

    def _source_for_slot(self, slot: str) -> VideoSource:
        if slot == "content":
            return self._content_source
        if slot == "real":
            return self._webcam_source
        return self._black_source

    def _read_slot_frame(self, slot: str, now: float) -> np.ndarray | None:
        src = self._source_for_slot(slot)
        try:
            return src.read(now)
        except Exception as exc:
            self._last_error = str(exc)
            logger.error("Erreur lecture source '%s': %s", slot, exc)
            return None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            with self._lock:
                slot = self._active_slot
                frame = self._read_slot_frame(slot, now)
                if frame is not None:
                    out_frame = frame
                    self._last_frame = frame
                else:
                    out_frame = self._last_frame

            try:
                self.sink.send(out_frame)
            except Exception as exc:
                self._last_error = f"Erreur envoi caméra virtuelle : {exc}"
                logger.error("Erreur sink.send: %s", exc)
                time.sleep(0.05)
                continue

            self.sink.sleep_until_next_frame()

    def _open_webcam_async(self, generation: int) -> None:
        """Ouvre la webcam physique en arrière-plan (Mode Cold) sans jamais geler la sortie."""
        try:
            self._webcam_source.open()
        except Exception as exc:
            with self._lock:
                if self._switch_generation == generation:
                    self._pending_slot = None
                    self._last_error = str(exc)
            logger.error("Échec ouverture webcam physique : %s", exc)
            self._emit("VCam — Erreur webcam", str(exc))
            return

        with self._lock:
            if self._stop_event.is_set() or self._switch_generation != generation:
                # L'utilisateur a re-basculé entre-temps : referme immédiatement la webcam (LED OFF)
                if not self.cfg.webcam.keep_open:
                    self._webcam_source.close()
                return
            self._active_slot = "real"
            self._pending_slot = None
            self._last_error = None
            cam_name = self._webcam_source.name
        self._emit("VCam → Caméra réelle", f"Active : {cam_name}")

    def switch(self, slot: str, *, target: str | None = None) -> dict[str, Any]:
        """Bascule vers 'content', 'real' ou 'black', avec changement à chaud optionnel du fichier."""
        if slot not in VALID_SLOTS:
            raise ValueError(f"Slot inconnu '{slot}'. Attendu : {', '.join(VALID_SLOTS)}.")

        # Changement de contenu à chaud (ex: `vcam content autre.mp4`) avant prise du verrou
        if slot == "content" and target is not None:
            new_source = build_content_source(self.cfg, self.normalizer, target=target)
            new_source.open()
            with self._lock:
                old_source = self._content_source
                self._content_source = new_source
                if old_source is not None and old_source is not new_source:
                    try:
                        old_source.close()
                    except Exception:
                        pass

        with self._lock:
            self._switch_generation += 1
            gen = self._switch_generation

            if slot == "real":
                if self._webcam_source.is_open:
                    self._active_slot = "real"
                    self._pending_slot = None
                    self._last_error = None
                    self._emit("VCam → Caméra réelle", f"Active : {self._webcam_source.name}")
                    return self.status()

                # Mode Cold : ouverture asynchrone pendant que la dernière frame continue à 30 FPS
                self._pending_slot = "real"
                self._last_error = None
                opener = threading.Thread(
                    target=self._open_webcam_async,
                    args=(gen,),
                    name=f"vcam-cold-open-{gen}",
                    daemon=True,
                )
                self._webcam_opener_thread = opener
                opener.start()
                return self.status()

            # Bascule vers 'content' ou 'black'
            target_src = self._source_for_slot(slot)
            if not target_src.is_open:
                try:
                    target_src.open()
                except SourceError as exc:
                    self._last_error = str(exc)
                    raise

            self._active_slot = slot
            self._pending_slot = None
            self._last_error = None

            # Mode Cold : libération immédiate de la webcam physique (LED éteinte aussitôt)
            if not self.cfg.webcam.keep_open and self._webcam_source.is_open:
                self._webcam_source.close()

            label = "Contenu" if slot == "content" else "Pause / Noir"
            self._emit(f"VCam → {label}", target_src.name)
            return self.status()

    def toggle(self) -> dict[str, Any]:
        """Bascule Contenu <-> Caméra réelle (si Pause ou en cours d'ouverture, bascule proprement)."""
        with self._lock:
            current = self._pending_slot or self._active_slot
            target = "content" if current == "real" else "real"
        return self.switch(target)

    def flip(self) -> dict[str, Any]:
        """Inverse horizontalement la source active à la volée."""
        with self._lock:
            src = self._source_for_slot(self._active_slot)
            src.set_flip(not src.flip_horizontal)
            state = "activé" if src.flip_horizontal else "désactivé"
            self._emit("VCam — Miroir", f"Flip horizontal {state} ({src.name})")
            return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            active_src = self._source_for_slot(self._active_slot)
            uptime = round(time.monotonic() - self._started_at, 1) if self._started_at else 0.0
            return {
                "mode": "standalone",
                "running": self.is_running,
                "active_slot": self._active_slot,
                "pending_slot": self._pending_slot,
                "active_source": active_src.info(),
                "webcam_mode": "warm" if self.cfg.webcam.keep_open else "cold",
                "webcam_open": self._webcam_source.is_open,
                "content_source": self._content_source.info(),
                "output": {
                    "backend": self.sink.backend_name,
                    "device": self.sink.device_name,
                    "native_fmt": self.sink.native_fmt,
                    "width": self.sink.width,
                    "height": self.sink.height,
                    "target_fps": self.sink.fps,
                    "current_fps": round(self.sink.current_fps, 1),
                    "frames_sent": self.sink.frames_sent,
                },
                "uptime_s": uptime,
                "rss_mb": get_process_rss_mb(),
                "last_error": self._last_error,
            }

    def stop(self) -> None:
        """Arrête proprement la boucle vidéo et libère toutes les caméras."""
        self._stop_event.set()
        with self._lock:
            self._switch_generation += 1
            self._pending_slot = None

        opener = self._webcam_opener_thread
        if opener is not None and opener.is_alive() and opener is not threading.current_thread():
            opener.join(timeout=2.0)

        loop = self._loop_thread
        if loop is not None and loop.is_alive() and loop is not threading.current_thread():
            loop.join(timeout=2.0)
        self._loop_thread = None

        for src in (self._webcam_source, self._content_source, self._black_source):
            try:
                src.close()
            except Exception:
                pass
        try:
            self.sink.close()
        except Exception:
            pass
