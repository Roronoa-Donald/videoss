"""Package des sources vidéo et fabrique utilitaire."""

from __future__ import annotations

from pathlib import Path

from vcam.config import AppConfig, infer_content_type
from vcam.engine.normalizer import FrameNormalizer
from vcam.sources.base import (
    CameraBusyError,
    CameraNotFoundError,
    SourceError,
    VideoSource,
)
from vcam.sources.image import ImageSource
from vcam.sources.screen import ScreenSource
from vcam.sources.solid import SolidSource
from vcam.sources.video import VideoFileSource
from vcam.sources.webcam import WebcamSource


def build_content_source(
    cfg: AppConfig,
    normalizer: FrameNormalizer,
    *,
    target: str | None = None,
    content_type: str | None = None,
) -> VideoSource:
    """Construit la source de contenu appropriée (vidéo boucle, image, écran ou pause)."""
    resolved_target = target if target is not None else cfg.content.path
    resolved_type = content_type
    if resolved_type is None:
        if target is not None:
            resolved_type = infer_content_type(target)
        elif resolved_target:
            resolved_type = cfg.content.default_type or infer_content_type(resolved_target)
        else:
            resolved_type = "black"

    if resolved_type == "black":
        return SolidSource(
            cfg.general.width,
            cfg.general.height,
            text=cfg.content.black_text,
            name="Écran Pause",
        )
    if resolved_type == "screen":
        return ScreenSource(
            normalizer,
            monitor=cfg.content.screen_monitor,
            flip_horizontal=cfg.content.flip_horizontal,
        )
    if not resolved_target:
        return SolidSource(
            cfg.general.width,
            cfg.general.height,
            text="Aucun contenu configuré",
            name="Écran Pause",
        )
    if resolved_type == "image":
        return ImageSource(
            Path(resolved_target),
            normalizer,
            flip_horizontal=cfg.content.flip_horizontal,
        )
    # Par défaut : vidéo / GIF en boucle
    return VideoFileSource(
        Path(resolved_target),
        normalizer,
        loop=cfg.content.video_loop,
        flip_horizontal=cfg.content.flip_horizontal,
        default_fps=cfg.general.fps,
    )


__all__ = [
    "CameraBusyError",
    "CameraNotFoundError",
    "ImageSource",
    "ScreenSource",
    "SolidSource",
    "SourceError",
    "VideoFileSource",
    "VideoSource",
    "WebcamSource",
    "build_content_source",
]
