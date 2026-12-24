"""Package des backends de sortie caméra virtuelle."""

from __future__ import annotations

from vcam.config import AppConfig
from vcam.output.base import OutputSinkError, VirtualCamSink
from vcam.output.dummy_sink import DummyVirtualCamSink
from vcam.output.pyvirtualcam_sink import PyVirtualCamSink


def build_output_sink(cfg: AppConfig, *, dummy: bool = False, fast_dummy: bool = False) -> VirtualCamSink:
    """Construit le sink de sortie adapté (pyvirtualcam ou dummy pour dry-run/tests)."""
    if dummy or cfg.output.backend == "dummy":
        return DummyVirtualCamSink(
            width=cfg.general.width,
            height=cfg.general.height,
            fps=cfg.general.fps,
            fast_mode=fast_dummy,
        )
    return PyVirtualCamSink(
        width=cfg.general.width,
        height=cfg.general.height,
        fps=cfg.general.fps,
        backend=cfg.output.backend,
        device=cfg.output.device,
    )


__all__ = [
    "DummyVirtualCamSink",
    "OutputSinkError",
    "PyVirtualCamSink",
    "VirtualCamSink",
    "build_output_sink",
]
