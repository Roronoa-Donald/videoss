"""Serveur IPC local (AF_UNIX 0600 sous POSIX, TCP 127.0.0.1 + jeton sous Windows)."""

from __future__ import annotations

import logging
import os
import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from vcam.ipc.protocol import (
    MAX_LINE_BYTES,
    RuntimeEndpoint,
    cleanup_runtime_files,
    decode_message,
    encode_message,
    unix_socket_path,
    write_runtime_endpoint,
)

logger = logging.getLogger("vcam.ipc.server")

CommandHandler = Callable[[str, dict[str, Any]], dict[str, Any]]


class IPCServer:
    """Écoute les commandes locales de la CLI et les transmet au contrôleur."""

    def __init__(
        self,
        handler: CommandHandler,
        *,
        mode: str = "standalone",
        force_tcp: bool = False,
    ) -> None:
        self._handler = handler
        self._mode = mode
        self._force_tcp = force_tcp
        self._token = secrets.token_hex(32)
        self._sock: socket.socket | None = None
        self._endpoint: RuntimeEndpoint | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def endpoint(self) -> RuntimeEndpoint | None:
        return self._endpoint

    def start(self) -> RuntimeEndpoint:
        self._stop_event.clear()
        use_unix = (
            not self._force_tcp
            and sys.platform != "win32"
            and hasattr(socket, "AF_UNIX")
        )

        if use_unix:
            sock_path = unix_socket_path()
            if sock_path.exists():
                try:
                    sock_path.unlink()
                except OSError:
                    pass
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(str(sock_path))
            try:
                os.chmod(sock_path, 0o600)
            except OSError:
                pass
            sock.listen(16)
            sock.settimeout(0.5)
            address = str(sock_path)
            transport = "unix"
        else:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.listen(16)
            sock.settimeout(0.5)
            address = f"127.0.0.1:{port}"
            transport = "tcp"

        self._sock = sock
        self._endpoint = RuntimeEndpoint(
            pid=os.getpid(),
            transport=transport,
            address=address,
            token=self._token,
            mode=self._mode,
            started_at=time.time(),
        )
        write_runtime_endpoint(self._endpoint)

        self._thread = threading.Thread(
            target=self._serve_loop,
            name="vcam-ipc-server",
            daemon=True,
        )
        self._thread.start()
        return self._endpoint

    def _serve_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_connection,
                args=(conn,),
                name="vcam-ipc-conn",
                daemon=True,
            ).start()

    def _handle_connection(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(5.0)
            try:
                data = bytearray()
                while len(data) < MAX_LINE_BYTES:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in chunk:
                        break
                if not data:
                    return
                line = bytes(data).split(b"\n", 1)[0]
                req = decode_message(line)
                if not secrets.compare_digest(str(req.get("token", "")), self._token):
                    conn.sendall(encode_message({"ok": False, "error": "Jeton IPC invalide."}))
                    return
                cmd = str(req.get("cmd", ""))
                args = req.get("args") if isinstance(req.get("args"), dict) else {}
                result = self._handler(cmd, args)
                conn.sendall(encode_message({"ok": True, "data": result}))
            except Exception as exc:
                logger.debug("Erreur traitement requête IPC : %s", exc)
                try:
                    conn.sendall(encode_message({"ok": False, "error": str(exc)}))
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        cleanup_runtime_files()
