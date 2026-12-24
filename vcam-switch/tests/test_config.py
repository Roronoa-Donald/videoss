"""Tests de configuration TOML, validation et détection de types de contenu."""

from __future__ import annotations

import pytest

from vcam.config import (
    AppConfig,
    get_config_path,
    infer_content_type,
    load_config,
    save_config,
)


def test_default_config_matches_user_preferences() -> None:
    cfg = AppConfig()
    cfg.validate()
    assert cfg.general.mode == "standalone"
    assert cfg.general.width == 1280
    assert cfg.general.height == 720
    assert cfg.general.fps == 30.0
    assert cfg.webcam.keep_open is False  # Mode Cold par défaut
    assert cfg.content.default_type == "video"  # Vidéo en boucle par défaut
    assert cfg.content.video_loop is True
    assert cfg.hotkeys.toggle == "ctrl+alt+4"


def test_config_roundtrip_save_and_load(tmp_path) -> None:
    cfg_file = tmp_path / "custom" / "config.toml"
    cfg = AppConfig()
    cfg.general.width = 1920
    cfg.general.height = 1080
    cfg.content.path = "/tmp/demo.mp4"
    cfg.hotkeys.toggle = "ctrl+alt+9"
    cfg.webcam.keep_open = False

    saved = save_config(cfg, cfg_file)
    assert saved == cfg_file.resolve()
    assert saved.exists()

    loaded = load_config(cfg_file)
    assert loaded.general.width == 1920
    assert loaded.general.height == 1080
    assert loaded.content.path == "/tmp/demo.mp4"
    assert loaded.hotkeys.toggle == "ctrl+alt+9"
    assert loaded.webcam.keep_open is False


def test_config_validation_rejects_odd_dimensions() -> None:
    cfg = AppConfig()
    cfg.general.width = 1281
    with pytest.raises(ValueError, match="paires"):
        cfg.validate()


def test_config_env_override(tmp_path, monkeypatch) -> None:
    target = tmp_path / "env_config.toml"
    monkeypatch.setenv("VCAM_CONFIG", str(target))
    assert get_config_path() == target.resolve()


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("demo.mp4", "video"),
        ("loop.MKV", "video"),
        ("anim.gif", "video"),
        ("slide.png", "image"),
        ("photo.webp", "image"),
        ("screen", "screen"),
        ("ecran", "screen"),
        ("black", "black"),
        ("pause", "black"),
    ],
)
def test_infer_content_type(target: str, expected: str) -> None:
    assert infer_content_type(target) == expected
