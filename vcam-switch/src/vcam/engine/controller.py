"""Contrôleur unifié abstrait au-dessus du mode autonome et du mode OBS WebSocket."""

from __future__ import annotations

from typing import Any, Protocol


class SwitchController(Protocol):
    """Interface commune pilotée par la CLI, le serveur IPC et les raccourcis globaux."""

    @property
    def is_running(self) -> bool: ...

    def start(self, initial_slot: str = "content") -> None: ...

    def toggle(self) -> dict[str, Any]: ...

    def switch(self, slot: str, *, target: str | None = None) -> dict[str, Any]: ...

    def flip(self) -> dict[str, Any]: ...

    def status(self) -> dict[str, Any]: ...

    def stop(self) -> None: ...
