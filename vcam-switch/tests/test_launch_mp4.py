"""Parcours du lanceur sans webcam ni changement de la configuration utilisateur."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from vcam import launch_mp4 as launcher
from vcam.config import load_config


@pytest.fixture
def clip(tmp_path, monkeypatch):
    monkeypatch.setenv("VCAM_CONFIG", str(tmp_path / "preferences.toml"))
    path = tmp_path / "Vidéo d'été [1] & test.MP4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25, (160, 120))
    assert writer.isOpened()
    for i in range(12):
        writer.write(np.full((120, 160, 3), (i * 10, 70, 80), np.uint8))
    writer.release()
    return path


def test_test_mode_decodes_without_driver_or_daemon(clip, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Le mode test doit rester local."))
    for name in ("get_active_endpoint", "list_virtual_outputs", "spawn_background_daemon"):
        monkeypatch.setattr(launcher, name, forbidden)
    assert launcher.launch(clip, test=True) == 0
    clip.write_bytes(b"not an mp4")
    with pytest.raises(RuntimeError):
        launcher.launch(clip, test=True)
    forbidden.assert_not_called()


def status(clip, frames=2, backend="obs"):
    return {
        "pid": 123,
        "running": True,
        "mode": "standalone",
        "active_slot": "content",
        "webcam_open": False,
        "active_source": {"type": "video", "path": str(clip), "open": True, "loop": True},
        "output": {"frames_sent": frames, "backend": backend, "device": "OBS Virtual Camera"},
    }


def fake_windows(monkeypatch):
    monkeypatch.setattr(launcher, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(launcher, "check_video", lambda *_: None)
    monkeypatch.setattr(launcher, "get_active_endpoint", lambda: None)
    monkeypatch.setattr(launcher, "list_virtual_outputs", lambda: [SimpleNamespace(ready=True)])


def test_cold_start_keeps_preferences_private(clip, monkeypatch):
    fake_windows(monkeypatch)
    config = clip.parent / "preferences.toml"
    prefs = '[webcam]\nkeep_open=true\n[hotkeys]\ntoggle="ctrl+f5"\n[obs]\npassword="private"'
    config.write_text(prefs, encoding="utf-8")
    paths = []

    def start(*, config_path, startup_timeout):
        paths.append(config_path)
        cfg = load_config(config_path)
        assert not cfg.webcam.keep_open
        assert cfg.content.video_loop and Path(cfg.content.path) == clip
        assert cfg.hotkeys.toggle == "ctrl+f5" and not cfg.obs.password
        return status(clip)

    monkeypatch.setattr(launcher, "spawn_background_daemon", start)
    monkeypatch.setattr(launcher, "send_command", lambda _: status(clip, 12))
    assert launcher.launch(clip) == 0
    assert not paths[0].exists()
    assert config.read_text(encoding="utf-8") == prefs


def test_relaunch_never_replaces_an_existing_stream(clip, monkeypatch):
    fake_windows(monkeypatch)
    monkeypatch.setattr(launcher, "get_active_endpoint", lambda: SimpleNamespace(pid=123))
    calls = Mock(side_effect=[status(clip), status(clip, 7), status(clip.with_name("other.mp4"))])
    monkeypatch.setattr(launcher, "send_command", calls)
    assert launcher.launch(clip) == 0
    with pytest.raises(RuntimeError, match="autre source"):
        launcher.launch(clip)
    assert [c.args for c in calls.call_args_list] == [("status",)] * 3


def test_missing_driver_does_not_claim_success(clip, monkeypatch):
    fake_windows(monkeypatch)
    monkeypatch.setattr(launcher, "list_virtual_outputs", lambda: [])
    assert launcher.launch(clip) == launcher.NO_DRIVER


@pytest.mark.parametrize("pid,should_stop", [(123, True), (999, False)])
def test_no_false_success_on_dummy_output(clip, monkeypatch, pid, should_stop):
    fake_windows(monkeypatch)
    endpoints = Mock(side_effect=[None, SimpleNamespace(pid=pid)])
    monkeypatch.setattr(launcher, "get_active_endpoint", endpoints)
    monkeypatch.setattr(
        launcher, "spawn_background_daemon", lambda **_: status(clip, backend="dummy")
    )
    send = Mock()
    monkeypatch.setattr(launcher, "send_command", send)
    with pytest.raises(RuntimeError):
        launcher.launch(clip)
    if should_stop:
        send.assert_called_once_with("stop")
    else:
        send.assert_not_called()


@pytest.mark.parametrize("names", [[], ["1.mp4", "2.MP4"], ["empty.mp4"]])
def test_powershell_rejects_invalid_root_before_install(tmp_path, names):
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        pytest.skip("PowerShell absent")
    folder = tmp_path / "racine [1] & test"
    folder.mkdir()
    script = folder / "Lancer-VCam.ps1"
    shutil.copyfile(Path(__file__).resolve().parents[2] / script.name, script)
    for name in names:
        (folder / name).touch()
    (folder / "nested").mkdir()
    (folder / "nested" / "ignored.mp4").touch()
    result = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "RemoteSigned",
            "-File",
            str(script),
            "-Test",
        ],
        cwd=tmp_path,
        timeout=20,
        capture_output=True,
    )
    assert result.returncode != 0
    assert b"MP4" in result.stderr
    assert not (folder / ".venv-vcam").exists()
