"""Client IPC ultra-rapide (< 20 ms) utilisé par `vcam toggle`, `vcam cam`, `vcam stop`."""

from __future__ import annotations

import socket
from typing import Any

from vcam.ipc.protocol import (
    MAX_LINE_BYTES,
    RuntimeEndpoint,
    cleanup_runtime_files,
    decode_message,
    encode_message,
    is_pid_alive,
    read_runtime_endpoint,
)


class IPCError(RuntimeError):
    """Erreur de communication entre la CLI et le moteur vcam."""


class DaemonNotRunningError(IPCError):
    """Aucun moteur vcam actif n'est joignable."""


def get_active_endpoint() -> RuntimeEndpoint | None:
    """Retourne l'endpoint IPC actif, ou nettoie un runtime.json orphelin."""
    endpoint = read_runtime_endpoint()
    if endpoint is None:
        return None
    if not is_pid_alive(endpoint.pid):
        cleanup_runtime_files()
        return None
    return endpoint


def send_command(
    cmd: str,
    args: dict[str, Any] | None = None,
    *,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Envoie une commande au moteur actif et retourne sa réponse JSON."""
    endpoint = get_active_endpoint()
    if endpoint is None:
        raise DaemonNotRunningError(
            "Aucun moteur vcam n'est en cours d'exécution. Lancez d'abord `vcam start` (ou `vcam start --bg`)."
        )

    sock: socket.socket
    try:
        if endpoint.transport == "unix":
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect(endpoint.address)
        else:
            host, port_str = endpoint.address.rsplit(":", 1)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect((host, int(port_str)))
    except OSError as exc:
        if not is_pid_alive(endpoint.pid):
            cleanup_runtime_files()
        raise DaemonNotRunningError(
            f"Impossible de joindre le moteur vcam ({exc}). Relancez `vcam start`."
        ) from exc

    with sock:
        payload = {
            "token": endpoint.token,
            "cmd": cmd,
            "args": args or {},
        }
        sock.sendall(encode_message(payload))
        buf = bytearray()
        while len(buf) < MAX_LINE_BYTES:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            if b"\n" in chunk:
                break
        if not buf:
            raise IPCError("Réponse vide du moteur vcam.")
        resp = decode_message(bytes(buf).split(b"\n", 1)[0])
        if not resp.get("ok"):
            raise IPCError(str(resp.get("error", "Erreur inconnue du moteur vcam.")))
        return dict(resp.get("data") or {})
