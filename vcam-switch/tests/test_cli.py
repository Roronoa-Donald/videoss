"""Tests end-to-end de la CLI `vcam` et du démon détaché (`--bg --dummy`)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from typer.testing import CliRunner

from vcam.cli import app

runner = CliRunner()


def _write_test_video(path: Path) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 15.0, (160, 120))
    assert writer.isOpened()
    for i in range(10):
        frame = np.full((120, 160, 3), (i * 20, 100, 180), dtype=np.uint8)
        writer.write(frame)
    writer.release()


def test_cli_version_and_devices() -> None:
    res = runner.invoke(app, ["version"])
    assert res.exit_code == 0
    assert "vcam-switch" in res.stdout

    res_dev = runner.invoke(app, ["devices"])
    assert res_dev.exit_code == 0
    assert "Webcams physiques" in res_dev.stdout


def test_cli_background_daemon_full_lifecycle(tmp_path: Path, monkeypatch) -> None:
    runtime_dir = tmp_path / "run"
    cfg_file = tmp_path / "config.toml"
    vid_file = tmp_path / "loop.avi"
    _write_test_video(vid_file)

    monkeypatch.setenv("VCAM_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("VCAM_CONFIG", str(cfg_file))

    # 1. Démarre le vrai démon détaché en mode simulation (--bg --dummy --no-hotkeys --no-notify)
    res_start = runner.invoke(
        app,
        [
            "start",
            "--bg",
            "--dummy",
            "--no-hotkeys",
            "--no-notify",
            "--width",
            "320",
            "--height",
            "180",
            "--fps",
            "30",
            "--content",
            str(vid_file),
        ],
    )
    assert res_start.exit_code == 0, res_start.stdout

    try:
        # 2. Vérifie `vcam status`
        res_st = runner.invoke(app, ["status"])
        assert res_st.exit_code == 0, res_st.stdout
        assert "loop.avi" in res_st.stdout
        assert "COLD" in res_st.stdout

        # 3. Bascule vers écran noir (`vcam black`) puis retour contenu (`vcam content`)
        res_blk = runner.invoke(app, ["black"])
        assert res_blk.exit_code == 0, res_blk.stdout
        assert "Pause" in res_blk.stdout or "noir" in res_blk.stdout

        res_cnt = runner.invoke(app, ["content"])
        assert res_cnt.exit_code == 0, res_cnt.stdout
        assert "loop.avi" in res_cnt.stdout

        # 4. Miroir à la volée (`vcam flip`)
        res_flip = runner.invoke(app, ["flip"])
        assert res_flip.exit_code == 0, res_flip.stdout
        assert "Flip horizontal" in res_flip.stdout
    finally:
        # 5. Arrêt propre (`vcam stop`)
        res_stop = runner.invoke(app, ["stop"])
        assert res_stop.exit_code == 0, res_stop.stdout
