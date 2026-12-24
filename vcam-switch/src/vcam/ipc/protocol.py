"""Protocole JSON-Lines et gestion du fichier runtime IPC Client <-> Moteur."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from vcam.config import get_runtime_dir

RUNTIME_FILENAME = "runtime.json"
SOCKET_FILENAME = "vcam.sock"
MAX_LINE_BYTES = 65536


@dataclass(frozen=True)
class RuntimeEndpoint:
    pid: int
    transport: str  # "unix" | "tcp"
    address: str  # chemin socket UNIX ou "127.0.0.1:PORT"
    token: str
    mode: str = "standalone"
    started_at: float = 0.0

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, raw: str) -> RuntimeEndpoint:
        data = json.loads(raw)
        return cls(
            pid=int(data["pid"]),
            transport=str(data["transport"]),
            address=str(data["address"]),
            token=str(data["token"]),
            mode=str(data.get("mode", "standalone")),
            started_at=float(data.get("started_at", 0.0)),
        )


def runtime_file_path() -> Path:
    return get_runtime_dir() / RUNTIME_FILENAME


def unix_socket_path() -> Path:
    return get_runtime_dir() / SOCKET_FILENAME


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == STILL_ACTIVE
                return False
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def write_runtime_endpoint(endpoint: RuntimeEndpoint) -> Path:
    path = runtime_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(endpoint.to_json(), encoding="utf-8")
    if sys.platform != "win32":
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
    os.replace(tmp_path, path)
    return path


def read_runtime_endpoint() -> RuntimeEndpoint | None:
    path = runtime_file_path()
    if not path.exists():
        return None
    try:
        return RuntimeEndpoint.from_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def cleanup_runtime_files() -> None:
    for p in (runtime_file_path(), unix_socket_path()):
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass


def encode_message(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def decode_message(line: bytes) -> dict[str, Any]:
    return json.loads(line.decode("utf-8").strip())
