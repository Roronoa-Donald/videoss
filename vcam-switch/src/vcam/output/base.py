"""Interface abstraite pour la sortie caméra virtuelle."""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class OutputSinkError(RuntimeError):
    """Erreur lors de l'ouverture ou de l'écriture vers la caméra virtuelle."""


class VirtualCamSink(ABC):
    """Contrat commun pour pyvirtualcam et les sorties simulées (tests/dry-run)."""

    def __init__(self, width: int, height: int, fps: float) -> None:
        self.width = int(width)
        self.height = int(height)
        self.fps = float(fps)

    @property
    @abstractmethod
    def device_name(self) -> str:
        """Nom du périphérique virtuel ouvert."""

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Nom du backend utilisé."""

    @property
    @abstractmethod
    def native_fmt(self) -> str:
        """Format de pixel natif du backend."""

    @property
    @abstractmethod
    def current_fps(self) -> float:
        """Framerate mesuré en temps réel."""

    @property
    @abstractmethod
    def frames_sent(self) -> int:
        """Nombre total de frames envoyées."""

    @abstractmethod
    def open(self) -> None:
        """Ouvre le périphérique de caméra virtuelle."""

    @abstractmethod
    def send(self, frame: np.ndarray) -> None:
        """Envoie une frame (H, W, 3) BGR uint8 C-contiguë."""

    @abstractmethod
    def sleep_until_next_frame(self) -> None:
        """Attend de façon adaptative la prochaine échéance de frame."""

    @abstractmethod
    def close(self) -> None:
        """Ferme proprement le périphérique virtuel."""
