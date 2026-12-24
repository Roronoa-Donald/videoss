"""Backend Linux Wayland via XDG Desktop Portal GlobalShortcuts (GNOME >= 48/50 & KDE Plasma)."""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil
import sys
import threading
from pathlib import Path

from vcam.hotkeys.base import HotkeyBackend, HotkeyBinding

logger = logging.getLogger("vcam.hotkeys.portal")

PORTAL_APP_ID = "io.github.vcamswitch.App"


def _ensure_portal_desktop_entry() -> Path:
    """Crée un .desktop utilisateur NoDisplay=true requis par xdg-desktop-portal >= 1.20."""
    apps_dir = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    desktop_file = apps_dir / f"{PORTAL_APP_ID}.desktop"
    if not desktop_file.exists():
        vcam_bin = shutil.which("vcam") or f"{sys.executable} -m vcam"
        desktop_file.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=VCam Switch\n"
            f"Exec={vcam_bin} toggle\n"
            "NoDisplay=true\n"
            "Categories=Utility;AudioVideo;\n",
            encoding="utf-8",
        )
    return desktop_file


class PortalHotkeyBackend(HotkeyBackend):
    """Utilise org.freedesktop.portal.GlobalShortcuts via dbus-next (Wayland officiel)."""

    backend_name = "portal"

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: Exception | None = None

    def start(self, bindings: list[HotkeyBinding]) -> None:
        if not sys.platform.startswith("linux"):
            raise RuntimeError("PortalHotkeyBackend est réservé à Linux.")
        if not bindings:
            return
        try:
            import dbus_next  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "Module `dbus-next` non installé (`pip install 'vcam-switch[wayland]'`)."
            ) from exc

        _ensure_portal_desktop_entry()
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(
            target=self._run_async,
            args=(list(bindings),),
            name="vcam-portal-hotkeys",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=6.0)
        if self._error is not None:
            raise self._error

    def _run_async(self, bindings: list[HotkeyBinding]) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._session_main(bindings))
        except Exception as exc:
            self._error = exc
            self._ready.set()
        finally:
            loop.close()
            self._loop = None

    async def _session_main(self, bindings: list[HotkeyBinding]) -> None:
        from dbus_next import Variant
        from dbus_next.aio import MessageBus

        bus = await MessageBus().connect()
        # Enregistrement app_id requis par xdg-desktop-portal >= 1.20 (GNOME 50+)
        try:
            reg_intro = await bus.introspect(
                "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
            )
            reg_obj = bus.get_proxy_object(
                "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", reg_intro
            )
            registry = reg_obj.get_interface("org.freedesktop.host.portal.Registry")
            await registry.call_register(PORTAL_APP_ID, {})
        except Exception:
            logger.debug("Registry.Register indisponible ou ignoré (portal < 1.20)")

        intro = await bus.introspect(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
        )
        portal_obj = bus.get_proxy_object(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", intro
        )
        gs = portal_obj.get_interface("org.freedesktop.portal.GlobalShortcuts")

        # Création de session GlobalShortcuts
        req_token = f"vcam_req_{secrets.token_hex(4)}"
        sess_token = f"vcam_sess_{secrets.token_hex(4)}"
        sender_name = bus.unique_name.lstrip(":").replace(".", "_")
        req_path = f"/org/freedesktop/portal/desktop/request/{sender_name}/{req_token}"

        session_future: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        def _on_create_response(response_code: int, results: dict) -> None:
            if session_future.done():
                return
            if response_code != 0:
                session_future.set_exception(
                    RuntimeError(f"GlobalShortcuts CreateSession refusé (code={response_code}).")
                )
            else:
                handle_var = results.get("session_handle")
                session_future.set_result(str(handle_var.value if hasattr(handle_var, "value") else handle_var))

        req_intro = await bus.introspect("org.freedesktop.portal.Desktop", req_path)
        req_obj = bus.get_proxy_object("org.freedesktop.portal.Desktop", req_path, req_intro)
        req_iface = req_obj.get_interface("org.freedesktop.portal.Request")
        req_iface.on_response(_on_create_response)

        await gs.call_create_session(
            {
                "handle_token": Variant("s", req_token),
                "session_handle_token": Variant("s", sess_token),
            }
        )
        session_handle = await asyncio.wait_for(session_future, timeout=5.0)

        # Association des raccourcis
        shortcuts_arg = [
            (
                b.action_id,
                {
                    "description": Variant("s", b.description),
                    "preferred_trigger": Variant("s", b.spec.to_xdg_trigger()),
                },
            )
            for b in bindings
        ]
        bind_token = f"vcam_bind_{secrets.token_hex(4)}"
        await gs.call_bind_shortcuts(
            session_handle,
            shortcuts_arg,
            "",
            {"handle_token": Variant("s", bind_token)},
        )

        callbacks = {b.action_id: b.callback for b in bindings}

        def _on_activated(_sess: str, shortcut_id: str, _ts: int, _opts: dict) -> None:
            cb = callbacks.get(shortcut_id)
            if cb is not None:
                threading.Thread(target=cb, name=f"vcam-hk-{shortcut_id}", daemon=True).start()

        gs.on_activated(_on_activated)
        self._ready.set()

        # Reste actif jusqu'à stop()
        stop_fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._stop_future = stop_fut
        try:
            await stop_fut
        finally:
            bus.disconnect()

    def stop(self) -> None:
        loop = self._loop
        fut = getattr(self, "_stop_future", None)
        if loop is not None and fut is not None and not fut.done():
            try:
                loop.call_soon_threadsafe(fut.set_result, None)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
