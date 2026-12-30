"""Validation et démarrage du MP4 choisi par Lancer-VCam.ps1."""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from vcam.config import AppConfig, get_runtime_dir, load_config, save_config
from vcam.daemon import spawn_background_daemon
from vcam.devices import list_virtual_outputs
from vcam.engine import StandalonePipeline
from vcam.ipc import get_active_endpoint, send_command

NO_DRIVER = 20


def prepare(video: Path) -> AppConfig:
    """Prendre en compte les préférences sans réécrire le TOML personnel."""
    if not video.is_file() or video.suffix.lower() != ".mp4":
        raise ValueError("Le MP4 sélectionné est introuvable.")
    cfg = load_config()
    cfg.general.mode = "standalone"
    cfg.content.default_type = "video"
    cfg.content.path = str(video.resolve())
    cfg.content.video_loop = True
    cfg.webcam.keep_open = False
    # Ne pas exporter de secret OBS ni hériter d'une sortie de simulation.
    cfg.obs = AppConfig().obs
    cfg.output.backend = "auto"
    cfg.output.device = "auto"
    return cfg


def matches(status: dict[str, Any], video: Path, *, simulation: bool = False) -> bool:
    source = status.get("active_source") or {}
    output = status.get("output") or {}
    return bool(
        status.get("running")
        and status.get("mode") == "standalone"
        and status.get("active_slot") == "content"
        and not status.get("pending_slot")
        and not status.get("webcam_open")
        and source.get("type") == "video"
        and source.get("open")
        and source.get("loop")
        and source.get("path")
        and Path(source["path"]).resolve() == video.resolve()
        and output.get("backend") in ({"dummy"} if simulation else {"obs", "unitycapture"})
    )


def check_video(cfg: AppConfig, video: Path) -> None:
    """Tester le vrai décodeur et le moteur en mémoire, sans pilote ni écoute clavier."""
    pipe = StandalonePipeline(cfg, dummy_output=True)
    try:
        pipe.start(initial_slot="content")
        deadline = time.monotonic() + 4
        while True:
            st = pipe.status()
            if st.get("last_error") or not matches(st, video, simulation=True):
                raise RuntimeError(st.get("last_error") or "Le moteur n'a pas pu lire ce MP4.")
            if st["output"]["frames_sent"] >= 3:
                return
            if time.monotonic() >= deadline:
                raise RuntimeError("Aucune progression du flux de test.")
            time.sleep(0.05)
    finally:
        pipe.stop()


def confirm_stream(status: dict[str, Any], video: Path) -> dict[str, Any]:
    """Ne jamais annoncer une diffusion si le moteur a basculé sur Pause."""
    if not matches(status, video):
        raise RuntimeError(
            status.get("last_error")
            or "VCam est déjà actif avec une autre source ou sortie. "
            "Utilisez -Etat puis -Arreter si vous souhaitez changer de session."
        )
    first = status["output"]["frames_sent"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.2)
        current = send_command("status")
        if current.get("pid") != status["pid"] or not matches(current, video):
            raise RuntimeError("La session ou la source a changé pendant le contrôle.")
        if current["output"]["frames_sent"] > first:
            return current
    raise RuntimeError("Le compteur d'images de la caméra virtuelle n'avance pas.")


def launch(video: Path, *, test: bool = False) -> int:
    cfg = prepare(video)
    check_video(cfg, video)
    if test:
        print("Test réussi. MP4 lu en mémoire, sans webcam ni diffusion.")
        return 0

    if sys.platform != "win32":
        raise RuntimeError("Le lancement rapide de la caméra nécessite Windows.")

    if get_active_endpoint() is not None:
        status = confirm_stream(send_command("status"), video)
        print("Cette vidéo est déjà diffusée. Session conservée.")
    else:
        if not any(device.ready for device in list_virtual_outputs()):
            print("Aucune caméra virtuelle OBS ou Unity Capture détectée.")
            return NO_DRIVER
        with tempfile.TemporaryDirectory(prefix="vcam-start-") as directory:
            path = save_config(cfg, Path(directory) / "launch.toml")
            started = spawn_background_daemon(config_path=path, startup_timeout=20)
        try:
            status = confirm_stream(started, video)
        except Exception:
            # Nettoyer seulement le processus créé ici, jamais une session préexistante.
            endpoint = get_active_endpoint()
            if endpoint is not None and endpoint.pid == started["pid"]:
                send_command("stop")
            raise

    print(
        f"Diffusion en boucle confirmée. Sélectionnez {status['output']['device']} dans votre application."
    )
    print("État et commandes disponibles avec Lancer-VCam.ps1 -Etat")
    print("Arrêt avec Lancer-VCam.ps1 -Arreter")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "test"))
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    try:
        return launch(args.video, test=args.mode == "test")
    except Exception as exc:
        print(f"VCam : {exc}", file=sys.stderr)
        if args.mode == "start":
            print(f"Journal du moteur : {get_runtime_dir() / 'vcam.log'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
