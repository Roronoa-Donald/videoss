"""Gestion de la configuration TOML et des répertoires runtime multiplateformes."""

from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import tomli_w
from platformdirs import user_cache_dir, user_config_dir, user_runtime_dir

APP_NAME = "vcam"

VALID_MODES = ("standalone", "obs")
VALID_FIT_MODES = ("fit", "cover", "stretch")
VALID_CONTENT_TYPES = ("video", "image", "screen", "black")
VALID_OUTPUT_BACKENDS = ("auto", "obs", "unitycapture", "v4l2loopback", "dummy")
VALID_HOTKEY_BACKENDS = ("auto", "win32", "pynput", "evdev", "portal", "none")


@dataclass
class GeneralConfig:
    mode: str = "standalone"
    width: int = 1280
    height: int = 720
    fps: float = 30.0
    fit_mode: str = "fit"
    notifications: bool = True
    log_level: str = "INFO"
    windows_tray: bool = True


@dataclass
class OutputConfig:
    backend: str = "auto"
    device: str = "auto"


@dataclass
class WebcamConfig:
    device: str = "auto"
    keep_open: bool = False  # Mode Cold par défaut : LED éteinte quand contenu actif
    flip_horizontal: bool = False
    capture_backend: str = "auto"  # auto | dshow | msmf | v4l2 | avfoundation
    fourcc: str = "MJPG"


@dataclass
class ContentConfig:
    default_type: str = "video"  # Vidéo en boucle par défaut
    path: str = ""
    video_loop: bool = True
    flip_horizontal: bool = False
    screen_monitor: int = 1
    black_text: str = "PAUSE"


@dataclass
class HotkeysConfig:
    backend: str = "auto"
    toggle: str = "ctrl+alt+4"
    real_cam: str = "ctrl+alt+1"
    content: str = "ctrl+alt+2"
    black: str = "ctrl+alt+0"
    toggle_backup: str = "shift+f9"


@dataclass
class ObsConfig:
    host: str = "localhost"
    port: int = 4455
    password: str = ""
    scene_content: str = "Contenu"
    scene_webcam: str = "Webcam"
    auto_start_virtual_cam: bool = True


@dataclass
class AppConfig:
    general: GeneralConfig = field(default_factory=GeneralConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    webcam: WebcamConfig = field(default_factory=WebcamConfig)
    content: ContentConfig = field(default_factory=ContentConfig)
    hotkeys: HotkeysConfig = field(default_factory=HotkeysConfig)
    obs: ObsConfig = field(default_factory=ObsConfig)

    def validate(self) -> None:
        if self.general.mode not in VALID_MODES:
            raise ValueError(
                f"Mode invalide '{self.general.mode}'. Attendu : {', '.join(VALID_MODES)}."
            )
        if self.general.width < 64 or self.general.height < 64:
            raise ValueError("La résolution minimale est 64x64.")
        if self.general.width % 2 != 0 or self.general.height % 2 != 0:
            raise ValueError(
                "La largeur et la hauteur doivent être paires (exigence NV12/I420/YUYV)."
            )
        if self.general.fps <= 0 or self.general.fps > 120:
            raise ValueError("Le framerate (fps) doit être compris entre 1 et 120.")
        if self.general.fit_mode not in VALID_FIT_MODES:
            raise ValueError(
                f"fit_mode invalide '{self.general.fit_mode}'. Attendu : {', '.join(VALID_FIT_MODES)}."
            )
        if self.output.backend not in VALID_OUTPUT_BACKENDS:
            raise ValueError(
                f"Backend de sortie invalide '{self.output.backend}'. Attendu : {', '.join(VALID_OUTPUT_BACKENDS)}."
            )
        if self.content.default_type not in VALID_CONTENT_TYPES:
            raise ValueError(
                f"Type de contenu invalide '{self.content.default_type}'. Attendu : {', '.join(VALID_CONTENT_TYPES)}."
            )
        if self.hotkeys.backend not in VALID_HOTKEY_BACKENDS:
            raise ValueError(
                f"Backend de raccourcis invalide '{self.hotkeys.backend}'. Attendu : {', '.join(VALID_HOTKEY_BACKENDS)}."
            )
        if not (1 <= self.obs.port <= 65535):
            raise ValueError("Le port OBS WebSocket doit être entre 1 et 65535.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AppConfig:
        def _merge(dc_cls: type, section: dict[str, Any] | None) -> Any:
            if not isinstance(section, dict):
                return dc_cls()
            valid_keys = dc_cls.__dataclass_fields__.keys()
            filtered = {k: v for k, v in section.items() if k in valid_keys}
            return dc_cls(**filtered)

        cfg = cls(
            general=_merge(GeneralConfig, raw.get("general")),
            output=_merge(OutputConfig, raw.get("output")),
            webcam=_merge(WebcamConfig, raw.get("webcam")),
            content=_merge(ContentConfig, raw.get("content")),
            hotkeys=_merge(HotkeysConfig, raw.get("hotkeys")),
            obs=_merge(ObsConfig, raw.get("obs")),
        )
        cfg.validate()
        return cfg


def get_config_path(custom_path: str | Path | None = None) -> Path:
    """Retourne le chemin du fichier config.toml."""
    if custom_path is not None:
        return Path(custom_path).expanduser().resolve()
    env_override = os.environ.get("VCAM_CONFIG")
    if env_override:
        return Path(env_override).expanduser().resolve()
    return Path(user_config_dir(APP_NAME)) / "config.toml"


def get_runtime_dir() -> Path:
    """Retourne un répertoire runtime fiable pour les fichiers PID, logs et socket IPC."""
    env_override = os.environ.get("VCAM_RUNTIME_DIR")
    if env_override:
        path = Path(env_override).expanduser().resolve()
    else:
        try:
            candidate = Path(user_runtime_dir(APP_NAME))
        except Exception:
            candidate = Path(user_cache_dir(APP_NAME))
        # Sous Linux/macOS, les sockets AF_UNIX ont une limite stricte (~104-108 octets).
        if len(str(candidate)) > 80:
            candidate = Path(user_cache_dir(APP_NAME))
        path = candidate
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_config(custom_path: str | Path | None = None) -> AppConfig:
    """Charge config.toml (ou retourne les valeurs par défaut si le fichier n'existe pas)."""
    path = get_config_path(custom_path)
    if not path.exists():
        return AppConfig()
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    return AppConfig.from_dict(data)


def save_config(cfg: AppConfig, custom_path: str | Path | None = None) -> Path:
    """Valide et écrit config.toml sur disque."""
    cfg.validate()
    path = get_config_path(custom_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = tomli_w.dumps(cfg.to_dict())
    path.write_text(content, encoding="utf-8")
    return path


def infer_content_type(target: str) -> str:
    """Déduit le type de source à partir d'un chemin ou d'un mot-clé CLI."""
    lowered = target.strip().lower()
    if lowered in ("black", "noir", "pause", "brb"):
        return "black"
    if lowered in ("screen", "ecran", "écran", "desktop"):
        return "screen"
    ext = Path(target).suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"):
        return "image"
    if ext in (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".gif", ".mpeg", ".mpg", ".flv"):
        return "video"
    return "video"
