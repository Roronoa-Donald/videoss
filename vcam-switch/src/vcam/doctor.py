"""Diagnostics système (`vcam doctor`) pour Windows, Linux (X11/Wayland) et macOS."""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from vcam.config import AppConfig, get_config_path, load_config
from vcam.devices import get_platform_summary, list_cameras, list_virtual_outputs
from vcam.hotkeys.windows_map import read_keyboard_map

CheckStatus = Literal["ok", "warn", "error"]


@dataclass(frozen=True)
class CheckResult:
    category: str
    status: CheckStatus
    detail: str
    fix_hint: str = ""


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _check_linux_v4l2() -> list[CheckResult]:
    results: list[CheckResult] = []
    module_loaded = Path("/sys/module/v4l2loopback").exists()
    voutputs = list_virtual_outputs()

    if not module_loaded:
        results.append(
            CheckResult(
                category="Pilote virtuel (Linux)",
                status="error",
                detail="Module noyau v4l2loopback non chargé.",
                fix_hint=(
                    "Exécutez `bash scripts/setup-linux-v4l2.sh` ou :\n"
                    "sudo apt install v4l2loopback-dkms && "
                    "sudo modprobe v4l2loopback devices=1 video_nr=10 card_label='VCam Switch' exclusive_caps=1"
                ),
            )
        )
        return results

    if not voutputs:
        results.append(
            CheckResult(
                category="Pilote virtuel (Linux)",
                status="warn",
                detail="Module v4l2loopback chargé mais aucun périphérique virtuel détecté.",
                fix_hint="sudo modprobe -r v4l2loopback && sudo modprobe v4l2loopback devices=1 video_nr=10 card_label='VCam Switch' exclusive_caps=1",
            )
        )
        return results

    labels = ", ".join(f"{v.device} ({v.label})" for v in voutputs)
    unwritable = [v for v in voutputs if not v.ready]
    if unwritable:
        results.append(
            CheckResult(
                category="Pilote virtuel (Linux)",
                status="error",
                detail=f"Périphérique(s) détecté(s) sans droit écriture : {labels}",
                fix_hint="Ajoutez votre utilisateur au groupe video : sudo usermod -aG video $USER (puis reconnectez votre session).",
            )
        )
    else:
        results.append(
            CheckResult(
                category="Pilote virtuel (Linux)",
                status="ok",
                detail=f"v4l2loopback prêt : {labels} (zéro OBS requis en mode autonome)",
            )
        )

    # Vérifie exclusive_caps si lisible dans sysfs
    caps_param = Path("/sys/module/v4l2loopback/parameters/exclusive_caps")
    if caps_param.exists():
        try:
            raw = caps_param.read_text(encoding="utf-8").strip()
            if raw and not any(part.strip() in ("1", "Y", "y") for part in raw.split(",")):
                results.append(
                    CheckResult(
                        category="Compatibilité Chrome/Zoom",
                        status="warn",
                        detail=f"exclusive_caps={raw} : Chrome/Meet/Zoom risquent de ne pas voir la caméra virtuelle.",
                        fix_hint="Rechargez v4l2loopback avec exclusive_caps=1 (via scripts/setup-linux-v4l2.sh).",
                    )
                )
        except OSError:
            pass
    return results


def _check_windows_driver() -> list[CheckResult]:
    voutputs = list_virtual_outputs()
    if voutputs:
        summary = ", ".join(f"{v.label} [{v.backend}]" for v in voutputs)
        return [
            CheckResult(
                category="Pilote virtuel (Windows)",
                status="ok",
                detail=f"Caméra virtuelle détectée : {summary} (fonctionne sans lancer OBS Studio)",
            )
        ]
    return [
        CheckResult(
            category="Pilote virtuel (Windows)",
            status="error",
            detail="Aucun pilote caméra virtuelle (Unity Capture ou OBS Virtual Camera) détecté.",
            fix_hint=(
                "Exécutez en PowerShell Administrateur `scripts/setup-windows-driver.ps1` pour installer "
                "Unity Capture (léger, sans OBS) ou installez OBS Studio puis laissez OBS fermé."
            ),
        )
    ]


def _check_macos_driver() -> list[CheckResult]:
    voutputs = list_virtual_outputs()
    if voutputs:
        return [
            CheckResult(
                category="Pilote virtuel (macOS)",
                status="ok",
                detail="OBS Virtual Camera (CMIO) détectée (OBS peut rester fermé).",
            )
        ]
    return [
        CheckResult(
            category="Pilote virtuel (macOS)",
            status="warn",
            detail="OBS Virtual Camera non détectée.",
            fix_hint="Installez OBS 30+, ouvrez-le une fois, cliquez Démarrer puis Arrêter la caméra virtuelle, puis fermez OBS.",
        )
    ]


def _check_hotkeys(session_info: dict[str, str]) -> CheckResult:
    session = session_info["session"]
    if sys.platform == "win32":
        return CheckResult(
            category="Raccourcis globaux",
            status="warn",
            detail=f"Raccourcis non testés. {read_keyboard_map().describe()}",
            fix_hint="Après démarrage, consultez vcam status. Testez la bascule et le menu Windows.",
        )
    if sys.platform == "darwin":
        return CheckResult(
            category="Raccourcis globaux",
            status="warn",
            detail="pynput (CGEventTap) requiert l'autorisation Accessibilité / Surveillance de l'entrée pour votre Terminal.",
            fix_hint="Réglages Système → Confidentialité et sécurité → Accessibilité & Surveillance de l'entrée.",
        )
    if session == "x11":
        ok = _has_module("pynput")
        return CheckResult(
            category="Raccourcis globaux",
            status="ok" if ok else "warn",
            detail="Session X11 : pynput opérationnel." if ok else "pynput non installé.",
            fix_hint="" if ok else "pip install pynput",
        )
    if session == "wayland":
        has_evdev = _has_module("evdev")
        in_input_group = False
        try:
            import grp

            input_gid = grp.getgrnam("input").gr_gid
            in_input_group = input_gid in os.getgroups()
        except Exception:
            pass

        if has_evdev and in_input_group:
            return CheckResult(
                category="Raccourcis globaux",
                status="ok",
                detail="Wayland détecté : evdev prêt (utilisateur dans le groupe `input`) + fallback raccourci bureau (`vcam toggle`).",
            )
        desktop = session_info.get("desktop", "Wayland")
        return CheckResult(
            category="Raccourcis globaux",
            status="warn",
            detail=f"Session Wayland ({desktop}) : pynput ne capte pas les touches globales sous Wayland.",
            fix_hint=(
                "Option recommandée (0 permission) : associez Ctrl+Alt+4 à la commande `vcam toggle` "
                "dans les raccourcis clavier de votre bureau (GNOME/KDE/Hyprland).\n"
                "Option directe evdev : `pip install 'vcam-switch[wayland]' && sudo usermod -aG input $USER`."
            ),
        )
    return CheckResult(
        category="Raccourcis globaux",
        status="warn",
        detail="Environnement sans serveur graphique (headless/SSH) : utilisez les commandes CLI (`vcam toggle`).",
    )


def run_doctor(cfg: AppConfig | None = None) -> list[CheckResult]:
    """Exécute tous les diagnostics système et retourne la liste ordonnée des résultats."""
    checks: list[CheckResult] = []
    info = get_platform_summary()
    checks.append(
        CheckResult(
            category="Environnement",
            status="ok",
            detail=f"{info['os']} {info['release']} ({info['arch']}) · Python {info['python']} · Session : {info['session']}",
        )
    )

    # Dépendances Python cœur
    core_mods = [
        ("pyvirtualcam", "pyvirtualcam"),
        ("cv2", "opencv-python-headless"),
        ("numpy", "numpy"),
        ("cv2_enumerate_cameras", "cv2-enumerate-cameras"),
        ("PIL", "Pillow"),
    ]
    missing_core = [pkg for mod, pkg in core_mods if not _has_module(mod)]
    if missing_core:
        checks.append(
            CheckResult(
                category="Modules Python cœur",
                status="error",
                detail=f"Modules manquants : {', '.join(missing_core)}",
                fix_hint="Exécutez `pip install -e .` dans le dossier vcam-switch.",
            )
        )
    else:
        checks.append(
            CheckResult(
                category="Modules Python cœur",
                status="ok",
                detail="pyvirtualcam, opencv-headless, numpy, cv2-enumerate-cameras et Pillow présents.",
            )
        )

    # Extras optionnels
    optional_status = []
    for label, mod in [
        ("OBS WS", "obsws_python"),
        ("Écran (mss)", "mss"),
        ("Notifications", "desktop_notifier"),
    ]:
        optional_status.append(f"{label}: {'OK' if _has_module(mod) else 'non installé'}")
    if sys.platform.startswith("linux"):
        optional_status.append(f"evdev: {'OK' if _has_module('evdev') else 'non installé'}")
        if shutil.which("notify-send"):
            optional_status.append("notify-send: OK")
    checks.append(
        CheckResult(
            category="Extras optionnels",
            status="ok",
            detail=" · ".join(optional_status),
        )
    )

    # Pilote de caméra virtuelle selon OS
    if sys.platform.startswith("linux"):
        checks.extend(_check_linux_v4l2())
    elif sys.platform == "win32":
        checks.extend(_check_windows_driver())
    elif sys.platform == "darwin":
        checks.extend(_check_macos_driver())

    # Webcams physiques
    physical_cams = list_cameras(include_virtual=False)
    if physical_cams:
        cam_list = ", ".join(f"{c.name} [{c.display_id}]" for c in physical_cams)
        checks.append(
            CheckResult(
                category="Webcam(s) physique(s)",
                status="ok",
                detail=cam_list,
            )
        )
    else:
        checks.append(
            CheckResult(
                category="Webcam(s) physique(s)",
                status="warn",
                detail="Aucune webcam physique détectée actuellement (brancher une webcam ou vérifier permissions).",
            )
        )

    # Raccourcis globaux
    checks.append(_check_hotkeys(info))

    # Configuration
    cfg_path = get_config_path()
    try:
        loaded = cfg if cfg is not None else load_config()
        if cfg_path.exists():
            detail = (
                f"{cfg_path} (mode={loaded.general.mode}, "
                f"{loaded.general.width}x{loaded.general.height}@{int(loaded.general.fps)}fps, "
                f"webcam={'warm' if loaded.webcam.keep_open else 'cold'})"
            )
            checks.append(CheckResult(category="Configuration", status="ok", detail=detail))
        else:
            checks.append(
                CheckResult(
                    category="Configuration",
                    status="warn",
                    detail=f"Aucun config.toml ({cfg_path}) — valeurs par défaut actives.",
                    fix_hint="Lancez `vcam init` pour créer votre configuration personnalisée.",
                )
            )
        if loaded.content.path:
            p = Path(loaded.content.path).expanduser()
            if p.exists():
                checks.append(
                    CheckResult(
                        category="Contenu par défaut",
                        status="ok",
                        detail=f"{loaded.content.default_type} : {p}",
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        category="Contenu par défaut",
                        status="warn",
                        detail=f"Fichier introuvable : {p}",
                        fix_hint="Mettez à jour le chemin via `vcam init` ou passez `--content <fichier>` à `vcam start`.",
                    )
                )
    except Exception as exc:
        checks.append(
            CheckResult(
                category="Configuration",
                status="error",
                detail=f"Erreur de lecture/validation ({cfg_path}) : {exc}",
                fix_hint="Corrigez le fichier TOML ou relancez `vcam init`.",
            )
        )

    return checks
