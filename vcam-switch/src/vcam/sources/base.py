"""Interface de base pour les sources vidéo (webcam, vidéo, image, écran, pause)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import numpy as np


class SourceError(RuntimeError):
    """Erreur générique lors de l'ouverture ou lecture d'une source vidéo."""


class CameraNotFoundError(SourceError):
    """Aucune webcam physique correspondante n'a été trouvée."""


class CameraBusyError(SourceError):
    """La webcam physique est déjà verrouillée par une autre application."""


class VideoSource(ABC):
    """Contrat commun à toutes les sources consommées par le pipeline."""

    source_type: str = "generic"

    def __init__(self, name: str, flip_horizontal: bool = False) -> None:
        self.name = name
        self.flip_horizontal = flip_horizontal
        self._is_open = False

    @property
    def is_open(self) -> bool:
        return self._is_open

    @abstractmethod
    def open(self) -> None:
        """Ouvre les ressources nécessaires (fichier, périphérique, flux)."""

    @abstractmethod
    def read(self, now: float) -> np.ndarray | None:
        """Retourne la prochaine frame normalisée (H, W, 3) BGR uint8, ou None si indisponible."""

    @abstractmethod
    def close(self) -> None:
        """Libère immédiatement toutes les ressources matérielles/fichiers."""

    def set_flip(self, flip: bool) -> None:
        self.flip_horizontal = flip

    def info(self) -> dict[str, Any]:
        return {
            "type": self.source_type,
            "name": self.name,
            "open": self._is_open,
            "flip_horizontal": self.flip_horizontal,
        }
