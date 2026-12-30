"""Tests du serveur et client IPC (Unix socket POSIX + TCP loopback sécurisé Windows)."""

from __future__ import annotations

import socket
import sys

import pytest

from vcam.ipc import (
    DaemonNotRunningError,
    IPCError,
    IPCServer,
    cleanup_runtime_files,
    send_command,
)
from vcam.ipc.protocol import encode_message, read_runtime_endpoint


@pytest.mark.parametrize("force_tcp", [False, True])
def test_ipc_roundtrip_and_token_security(tmp_path, monkeypatch, force_tcp: bool) -> None:
    monkeypatch.setenv("VCAM_RUNTIME_DIR", str(tmp_path))

    state = {"count": 0}

    def _handler(cmd: str, args: dict) -> dict:
        if cmd == "ping":
            state["count"] += 1
            return {"pong": args.get("msg", "ok"), "count": state["count"]}
        raise ValueError("commande inconnue")

    server = IPCServer(_handler, mode="standalone", force_tcp=force_tcp)
    ep = server.start()
    try:
        expect_tcp = force_tcp or sys.platform == "win32" or not hasattr(socket, "AF_UNIX")
        assert ep.transport == ("tcp" if expect_tcp else "unix")
        resp = send_command("ping", {"msg": "salut"})
        assert resp == {"pong": "salut", "count": 1}

        with pytest.raises(IPCError, match="inconnue"):
            send_command("unknown_cmd")

        # Vérifie que toute requête avec mauvais jeton est rejetée
        if ep.transport == "tcp":
            host, port = ep.address.rsplit(":", 1)
            raw_sock = socket.create_connection((host, int(port)), timeout=2.0)
        else:
            raw_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            raw_sock.connect(ep.address)
        with raw_sock:
            raw_sock.sendall(encode_message({"token": "wrong-token", "cmd": "ping", "args": {}}))
            reply = raw_sock.recv(4096).decode("utf-8")
            assert '"ok": false' in reply.lower()
    finally:
        server.stop()

    assert read_runtime_endpoint() is None
    with pytest.raises(DaemonNotRunningError):
        send_command("ping")
    cleanup_runtime_files()
