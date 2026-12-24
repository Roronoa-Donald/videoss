"""Énumération multiplateforme des webcams physiques et caméras virtuelles."""

from __future__ import annotations

import os
import platform
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

VIRTUAL_CAMERA_KEYWORDS: tuple[str, ...] = (
    "obs virtual camera",
    "obs-camera",
    "unity video capture",
    "vcam switch",
    "v4l2loopback",
    "dummy video device",
    "virtual camera",
    "virtualcam",
    "manycam",
    "snap camera",
    "iriun",
    "droidcam",
    "akvirtualcamera",
    "camo",
    "splitcam",
)


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str
    path: str = ""
    backend_id: int = 0
    backend_name: str = "ANY"
    vid: int | None = None
    pid: int | None = None
    is_virtual: bool = False

    @property
    def display_id(self) -> str:
        if self.path and self.path.startswith("/dev/video"):
            return self.path
        return str(self.index)


@dataclass(frozen=True)
class VirtualOutputDevice:
    backend: str
    device: str
    label: str
    ready: bool = True
    note: str = ""


def is_virtual_camera_name(name: str, path: str = "") -> bool:
    """Détecte si un périphérique caméra est une caméra virtuelle (anti-boucle)."""
    lowered = name.lower()
    if any(kw in lowered for kw in VIRTUAL_CAMERA_KEYWORDS):
        return True
    if sys.platform.startswith("linux") and path:
        dev_name = Path(path).name
        if (Path("/sys/devices/virtual/video4linux") / dev_name).exists():
            return True
    return False


def _linux_virtual_video_nodes() -> dict[str, str]:
    """Retourne { '/dev/videoN': 'card_label' } pour les périphériques v4l2loopback actifs."""
    result: dict[str, str] = {}
    virt_dir = Path("/sys/devices/virtual/video4linux")
    if not virt_dir.exists():
        return result
    for entry in sorted(virt_dir.iterdir()):
        if not entry.name.startswith("video"):
            continue
        dev_path = f"/dev/{entry.name}"
        name_file = entry / "name"
        label = entry.name
        if name_file.exists():
            try:
                label = name_file.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                pass
        result[dev_path] = label
    return result


def _enumerate_linux_sysfs_fallback() -> list[CameraDevice]:
    """Fallback fiable sur Linux via /sys/class/video4linux sans ouvrir les caméras."""
    devices: list[CameraDevice] = []
    v4l_dir = Path("/sys/class/video4linux")
    if not v4l_dir.exists():
        return devices
    virtual_nodes = _linux_virtual_video_nodes()
    for entry in sorted(v4l_dir.iterdir(), key=lambda p: p.name):
        match = re.fullmatch(r"video(\d+)", entry.name)
        if not match:
            continue
        idx = int(match.group(1))
        dev_path = f"/dev/{entry.name}"
        name = entry.name
        name_file = entry / "name"
        if name_file.exists():
            try:
                name = name_file.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                pass
        # Écarte les nœuds metadata (index != 0) qui ne capturent pas d'image
        index_file = entry / "index"
        if index_file.exists():
            try:
                sub_index = int(index_file.read_text(encoding="utf-8").strip())
                if sub_index != 0 and dev_path not in virtual_nodes:
                    continue
            except (OSError, ValueError):
                pass
        is_virt = dev_path in virtual_nodes or is_virtual_camera_name(name, dev_path)
        devices.append(
            CameraDevice(
                index=idx,
                name=name,
                path=dev_path,
                backend_id=200,  # cv2.CAP_V4L2
                backend_name="V4L2",
                is_virtual=is_virt,
            )
        )
    return devices


def _backend_label(backend_id: int) -> str:
    mapping = {
        0: "ANY",
        200: "V4L2",
        700: "DSHOW",
        1200: "AVFOUNDATION",
        1400: "MSMF",
        1800: "GSTREAMER",
    }
    return mapping.get(backend_id, str(backend_id))


def list_cameras(include_virtual: bool = True) -> list[CameraDevice]:
    """Liste toutes les caméras visibles par OpenCV avec leurs noms lisibles."""
    found: list[CameraDevice] = []
    try:
        import cv2
        from cv2_enumerate_cameras import enumerate_cameras

        if sys.platform == "win32":
            # Priorité à DirectShow (ouverture rapide, évite la latence MSMF)
            backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF]
        elif sys.platform.startswith("linux"):
            backends = [cv2.CAP_V4L2]
        elif sys.platform == "darwin":
            backends = [cv2.CAP_AVFOUNDATION]
        else:
            backends = [cv2.CAP_ANY]

        seen_keys: set[tuple[str, str]] = set()
        for backend in backends:
            try:
                infos = enumerate_cameras(backend)
            except Exception:
                continue
            for info in infos:
                name = (getattr(info, "name", "") or f"Camera {info.index}").strip()
                path = (getattr(info, "path", "") or "").strip()
                key = (name.lower(), path.lower() or str(info.index))
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                b_id = int(getattr(info, "backend", backend) or backend)
                found.append(
                    CameraDevice(
                        index=int(info.index),
                        name=name,
                        path=path,
                        backend_id=b_id,
                        backend_name=_backend_label(b_id),
                        vid=getattr(info, "vid", None),
                        pid=getattr(info, "pid", None),
                        is_virtual=is_virtual_camera_name(name, path),
                    )
                )
            if found and sys.platform == "win32":
                # Si DSHOW a trouvé des périphériques, on n'ajoute pas les doublons MSMF
                break
    except Exception:
        pass

    if not found and sys.platform.startswith("linux"):
        found = _enumerate_linux_sysfs_fallback()

    if not include_virtual:
        return [cam for cam in found if not cam.is_virtual]
    return found


def list_virtual_outputs() -> list[VirtualOutputDevice]:
    """Détecte les périphériques de caméra virtuelle prêts à recevoir un flux."""
    outputs: list[VirtualOutputDevice] = []

    if sys.platform.startswith("linux"):
        for dev_path, label in _linux_virtual_video_nodes().items():
            writable = os.access(dev_path, os.R_OK | os.W_OK)
            note = "Prêt" if writable else "Permission R/W manquante (groupe video)"
            outputs.append(
                VirtualOutputDevice(
                    backend="v4l2loopback",
                    device=dev_path,
                    label=label,
                    ready=writable,
                    note=note,
                )
            )
        return outputs

    if sys.platform == "win32":
        cams = list_cameras(include_virtual=True)
        for cam in cams:
            lowered = cam.name.lower()
            if "unity video capture" in lowered:
                outputs.append(
                    VirtualOutputDevice(
                        backend="unitycapture",
                        device=cam.name,
                        label=cam.name,
                        ready=True,
                        note="Pilote DirectShow Unity Capture (indépendant d'OBS)",
                    )
                )
            elif "obs virtual camera" in lowered:
                outputs.append(
                    VirtualOutputDevice(
                        backend="obs",
                        device="OBS Virtual Camera",
                        label=cam.name,
                        ready=True,
                        note="Pilote DirectShow OBS (fonctionne sans lancer OBS Studio)",
                    )
                )
        return outputs

    if sys.platform == "darwin":
        cams = list_cameras(include_virtual=True)
        for cam in cams:
            if "obs virtual camera" in cam.name.lower():
                outputs.append(
                    VirtualOutputDevice(
                        backend="obs",
                        device="OBS Virtual Camera",
                        label=cam.name,
                        ready=True,
                        note="Extension CMIO OBS (macOS 13+ / OBS 30+)",
                    )
                )
        return outputs

    return outputs


def resolve_physical_webcam(
    selector: str = "auto",
    exclude_output_device: str | None = None,
    cameras: Iterable[CameraDevice] | None = None,
) -> CameraDevice | None:
    """Résout la webcam physique à ouvrir tout en empêchant les boucles infinies."""
    all_cams = list(cameras) if cameras is not None else list_cameras(include_virtual=True)
    excluded_norm = (exclude_output_device or "").strip().lower()

    def _is_excluded(cam: CameraDevice) -> bool:
        if not excluded_norm or excluded_norm == "auto":
            return False
        return (
            cam.path.lower() == excluded_norm
            or cam.name.lower() == excluded_norm
            or str(cam.index) == excluded_norm
        )

    sel = (selector or "auto").strip()
    sel_lower = sel.lower()

    if sel_lower == "auto":
        physical = [c for c in all_cams if not c.is_virtual and not _is_excluded(c)]
        return physical[0] if physical else None

    # Sélection par index numérique explicite (ex: "0")
    if sel.isdigit():
        target_idx = int(sel)
        for cam in all_cams:
            if cam.index == target_idx and not _is_excluded(cam):
                return cam
        # Permet l'ouverture directe même si l'énumération est indisponible
        return CameraDevice(index=target_idx, name=f"Camera #{target_idx}")

    # Sélection par chemin Linux (/dev/video0)
    if sel.startswith("/dev/video"):
        for cam in all_cams:
            if cam.path == sel and not _is_excluded(cam):
                return cam
        match = re.fullmatch(r"/dev/video(\d+)", sel)
        if match:
            return CameraDevice(index=int(match.group(1)), name=sel, path=sel, backend_id=200, backend_name="V4L2")
        return None

    # Sélection par nom (correspondance exacte puis partielle insensible à la casse)
    non_excluded = [c for c in all_cams if not _is_excluded(c)]
    for cam in non_excluded:
        if cam.name.lower() == sel_lower:
            return cam
    for cam in non_excluded:
        if sel_lower in cam.name.lower():
            return cam
    return None


def get_platform_summary() -> dict[str, str]:
    """Retourne un résumé synthétique de l'OS et du serveur graphique."""
    session = "native"
    desktop = ""
    if sys.platform.startswith("linux"):
        if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            session = "wayland"
        elif os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11":
            session = "x11"
        else:
            session = "headless"
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "") or os.environ.get("DESKTOP_SESSION", "")
    elif sys.platform == "win32":
        session = "win32"
        desktop = f"Windows {platform.release()}"
    elif sys.platform == "darwin":
        session = "quartz"
        desktop = f"macOS {platform.mac_ver()[0]}"

    return {
        "os": platform.system(),
        "release": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "session": session,
        "desktop": desktop,
    }
