"""Interface en ligne de commande (CLI) simple et rapide pour vcam-switch."""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any

import typer
from rich import box
from rich.console import Console
from rich.live import Live
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from vcam import __version__
from vcam.config import (
    AppConfig,
    get_config_path,
    infer_content_type,
    load_config,
    save_config,
)
from vcam.daemon import VCamDaemon, spawn_background_daemon
from vcam.devices import list_cameras, list_virtual_outputs
from vcam.doctor import run_doctor
from vcam.hotkeys import parse_hotkey
from vcam.hotkeys.windows_map import KeyboardMap
from vcam.ipc import DaemonNotRunningError, IPCError, send_command

app = typer.Typer(
    name="vcam",
    help="Commutateur de caméra virtuelle léger en terminal (Contenu <-> Webcam réelle).",
    no_args_is_help=True,
    add_completion=True,
)
console = Console()


def _configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _apply_overrides(
    cfg: AppConfig,
    *,
    content: str | None = None,
    webcam: str | None = None,
    obs_mode: bool = False,
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    warm: bool | None = None,
    backend: str | None = None,
    device: str | None = None,
    no_notify: bool = False,
    hotkey_toggle: str | None = None,
) -> AppConfig:
    if obs_mode:
        cfg.general.mode = "obs"
    if content is not None:
        inferred = infer_content_type(content)
        cfg.content.default_type = inferred
        if inferred in ("video", "image"):
            cfg.content.path = str(Path(content).expanduser().resolve())
    if webcam is not None:
        cfg.webcam.device = webcam
    if width is not None:
        cfg.general.width = width
    if height is not None:
        cfg.general.height = height
    if fps is not None:
        cfg.general.fps = fps
    if warm is not None:
        cfg.webcam.keep_open = warm
    if backend is not None:
        cfg.output.backend = backend
    if device is not None:
        cfg.output.device = device
    if no_notify:
        cfg.general.notifications = False
    if hotkey_toggle is not None:
        parse_hotkey(hotkey_toggle)  # valide immédiatement
        cfg.hotkeys.toggle = hotkey_toggle
    cfg.validate()
    return cfg


def _render_status_panel(st: dict[str, Any]) -> Panel:
    slot = str(st.get("active_slot", "?"))
    pending = st.get("pending_slot")
    src = st.get("active_source") or {}
    out = st.get("output") or {}
    hk = st.get("hotkeys") or {}

    if pending == "real":
        badge = "[bold yellow]OUVERTURE WEBCAM (Cold)...[/bold yellow]"
    elif slot == "real":
        badge = "[bold green]● CAMÉRA RÉELLE[/bold green]"
    elif slot == "black":
        badge = "[bold dim]■ PAUSE / ÉCRAN NOIR[/bold dim]"
    else:
        badge = "[bold cyan]▶ CONTENU PROJETÉ[/bold cyan]"

    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold dim", justify="right")
    table.add_column()

    table.add_row("État actif", f"{badge}  ({src.get('name', '-')})")
    table.add_row("Mode moteur", f"{st.get('mode', 'standalone')}  ·  Webcam : [bold]{st.get('webcam_mode', 'cold').upper()}[/bold] (LED {'ON' if st.get('webcam_open') else 'OFF'})")
    table.add_row(
        "Caméra virtuelle",
        f"{out.get('device', '-')} ({out.get('backend', '-')}) · "
        f"{out.get('width', '?')}x{out.get('height', '?')} @ {out.get('current_fps', 0.0)}/{out.get('target_fps', 30)} FPS",
    )
    table.add_row("Ressources", f"RAM : [bold]{st.get('rss_mb', 0.0)} Mo[/bold] · PID : {st.get('pid', '-')} · Uptime : {st.get('uptime_s', 0.0)} s")

    bindings = hk.get("bindings") or {}
    binding_states = hk.get("binding_states") or {}
    hk_backend = hk.get("backend", "none")
    if binding_states:
        labels = {
            "confirmed": "enregistré",
            "refused": "[yellow]refusé[/yellow]",
            "unverified": "non confirmé",
            "invalid": "invalide ou en double",
            "disabled": "désactivé",
        }
        action_names = {
            "toggle": "Bascule", "toggle_backup": "Secours", "real_cam": "Caméra",
            "content": "Contenu", "black": "Pause",
        }
        table.add_row(f"Raccourcis ({hk_backend})", "État de l’enregistrement, frappe non vérifiée")
        for action, entry in binding_states.items():
            key = escape(entry["key"] or "—")
            label = labels.get(entry["state"], "non vérifié")
            table.add_row(action_names.get(action, escape(action)), f"{key} · {label}")
        if hk.get("retry_seconds") and any(e["state"] == "refused" for e in binding_states.values()):
            table.add_row("Reprise", f"Nouvel essai toutes les {hk['retry_seconds']:g} s pour les refus.")
        if hk.get("scancode_map") and (hk["scancode_map"] != "absent" or hk.get("map_changed")):
            message = KeyboardMap(hk["scancode_map"]).describe()
            if hk.get("map_changed"):
                message += " Modification détectée depuis le lancement."
            if hk.get("possibly_affected"):
                actions = ", ".join(action_names.get(a, a) for a in hk["possibly_affected"])
                message += f" Touches à vérifier pour {actions}."
            table.add_row("Registre Windows", f"[yellow]{escape(message)}[/yellow]")
    elif hk_backend != "none" and bindings:
        hk_str = "  |  ".join(f"{escape(k)}: {escape(v)} (non vérifié)" for k, v in bindings.items())
        table.add_row(f"Raccourcis ({hk_backend})", hk_str)
    else:
        table.add_row("Raccourcis globaux", "[yellow]Non confirmés[/yellow] (utilisez les contrôles visibles de l'application)")

    if "windows_tray" in st:
        tray = {
            "starting": "Démarrage du menu Windows",
            "ready": "Clic droit sur VCam près de l’horloge",
            "unavailable": "Menu Windows indisponible",
            "disabled": "Menu Windows désactivé",
        }
        table.add_row("Autres commandes", f"{tray.get(st['windows_tray'], 'Menu non vérifié')} · vcam toggle")

    if st.get("last_error"):
        table.add_row("Dernière alerte", f"[bold red]{st['last_error']}[/bold red]")
    if hk.get("warning"):
        table.add_row("Info raccourcis", f"[yellow]{escape(hk['warning'])}[/yellow]")

    return Panel(
        table,
        title=f"[bold]VCam Switch v{__version__}[/bold]",
        subtitle=r"[dim]Touches : \[Espace] Basculer · \[1] Webcam · \[2] Contenu · \[b] Pause · \[f] Flip · \[q] Quitter[/dim]",
        border_style="cyan",
        box=box.ROUNDED,
    )


def _read_nonblocking_key(timeout: float = 0.25) -> str | None:
    """Lit une touche unique dans le terminal sans bloquer (Windows & POSIX)."""
    if not sys.stdin.isatty():
        time.sleep(timeout)
        return None
    if sys.platform == "win32":
        import msvcrt

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                return ch
            time.sleep(0.03)
        return None

    import select

    rlist, _, _ = select.select([sys.stdin], [], [], timeout)
    if rlist:
        return sys.stdin.read(1)
    return None


def _run_foreground_interactive(daemon: VCamDaemon) -> None:
    """Affiche le tableau de bord live dans le terminal et gère les touches rapides."""
    stdin_is_tty = sys.stdin.isatty()
    old_termios = None
    if stdin_is_tty and sys.platform != "win32":
        import termios
        import tty

        try:
            old_termios = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        except Exception:
            old_termios = None

    try:
        with Live(_render_status_panel(daemon.status()), console=console, refresh_per_second=4) as live:
            while not daemon.stop_event.is_set():
                ch = _read_nonblocking_key(0.25)
                if ch is not None:
                    low = ch.lower()
                    try:
                        if low in ("q", "\x03"):  # q ou Ctrl+C
                            daemon.request_stop()
                            break
                        if ch == " ":
                            daemon.controller.toggle()
                        elif low == "1":
                            daemon.controller.switch("real")
                        elif low == "2":
                            daemon.controller.switch("content")
                        elif low == "b":
                            daemon.controller.switch("black")
                        elif low == "f":
                            daemon.controller.flip()
                    except Exception as exc:
                        console.print(f"[red]Action impossible :[/red] {exc}")
                live.update(_render_status_panel(daemon.status()))
    except KeyboardInterrupt:
        daemon.request_stop()
    finally:
        if old_termios is not None and sys.platform != "win32":
            import termios

            try:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_termios)
            except Exception:
                pass


@app.command()
def version() -> None:
    """Affiche la version de vcam-switch."""
    console.print(f"vcam-switch [bold cyan]{__version__}[/bold cyan]")


@app.command()
def doctor(
    config: Path | None = typer.Option(None, "--config", help="Chemin vers un config.toml personnalisé."),
) -> None:
    """Vérifie votre environnement (pilote virtuel, webcams, raccourcis, config)."""
    cfg = load_config(config) if config else None
    results = run_doctor(cfg)

    table = Table(title="Diagnostic VCam Switch", box=box.ROUNDED, show_lines=True)
    table.add_column("Composant", style="bold")
    table.add_column("Statut", justify="center")
    table.add_column("Détails & Actions recommandées")

    style_map = {
        "ok": "[bold green]OK[/bold green]",
        "warn": "[bold yellow]WARN[/bold yellow]",
        "error": "[bold red]ERREUR[/bold red]",
    }
    has_error = False
    for r in results:
        if r.status == "error":
            has_error = True
        msg = r.detail
        if r.fix_hint:
            msg += f"\n[dim]→ {r.fix_hint}[/dim]"
        table.add_row(r.category, style_map[r.status], msg)

    console.print(table)
    if has_error:
        raise typer.Exit(code=1)


@app.command()
def devices() -> None:
    """Liste les webcams physiques et les caméras virtuelles disponibles."""
    cams = list_cameras(include_virtual=True)
    vouts = list_virtual_outputs()

    t_phys = Table(title="Webcams physiques (sources)", box=box.ROUNDED)
    t_phys.add_column("ID / Index", style="cyan")
    t_phys.add_column("Nom")
    t_phys.add_column("Backend", style="dim")
    t_phys.add_column("Chemin", style="dim")

    phys_cams = [c for c in cams if not c.is_virtual]
    if phys_cams:
        for c in phys_cams:
            t_phys.add_row(c.display_id, c.name, c.backend_name, c.path or "-")
    else:
        t_phys.add_row("-", "[yellow]Aucune webcam physique détectée[/yellow]", "-", "-")
    console.print(t_phys)

    t_virt = Table(title="Caméras virtuelles (sorties)", box=box.ROUNDED)
    t_virt.add_column("Backend", style="magenta")
    t_virt.add_column("Périphérique")
    t_virt.add_column("Nom / Label")
    t_virt.add_column("État")

    if vouts:
        for v in vouts:
            state = "[green]Prêt[/green]" if v.ready else f"[red]{v.note}[/red]"
            t_virt.add_row(v.backend, v.device, v.label, state)
    else:
        t_virt.add_row("-", "[yellow]Aucune caméra virtuelle prête[/yellow]", "-", "Lancez `vcam doctor`")
    console.print(t_virt)


@app.command()
def init(
    config: Path | None = typer.Option(None, "--config", help="Chemin du fichier config.toml à générer."),
) -> None:
    """Assistant interactif dans le terminal pour créer config.toml."""
    cfg = load_config(config)
    target_path = get_config_path(config)
    console.print(Panel.fit(f"[bold cyan]Configuration rapide de vcam[/bold cyan]\nFichier : {target_path}"))

    phys_cams = list_cameras(include_virtual=False)
    if phys_cams:
        console.print("\n[bold]Webcams physiques détectées :[/bold]")
        for i, cam in enumerate(phys_cams):
            console.print(f"  [{i}] {cam.name} ({cam.display_id})")

    cfg.webcam.device = Prompt.ask(
        "Webcam réelle (nom, index ou 'auto')",
        default=cfg.webcam.device,
    )
    content_path = Prompt.ask(
        "Chemin vers votre vidéo en boucle (ou image) par défaut (vide = Pause)",
        default=cfg.content.path,
    ).strip()
    cfg.content.path = content_path
    cfg.content.default_type = infer_content_type(content_path) if content_path else "black"

    cfg.webcam.keep_open = Confirm.ask(
        "Garder la webcam allumée en veille (Warm, bascule <35ms) ? [Non = Mode Cold recommandé, LED éteinte]",
        default=cfg.webcam.keep_open,
    )

    while True:
        hk = Prompt.ask("Raccourci global de bascule Contenu <-> Webcam", default=cfg.hotkeys.toggle)
        try:
            parse_hotkey(hk)
            cfg.hotkeys.toggle = hk
            break
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")

    cfg.general.width = int(Prompt.ask("Largeur sortie (px)", default=str(cfg.general.width)))
    cfg.general.height = int(Prompt.ask("Hauteur sortie (px)", default=str(cfg.general.height)))
    cfg.general.fps = float(Prompt.ask("FPS cible", default=str(int(cfg.general.fps))))

    saved = save_config(cfg, config)
    console.print(f"\n[bold green]Configuration enregistrée :[/bold green] {saved}")
    console.print("Lancez maintenant [bold cyan]vcam doctor[/bold cyan] puis [bold cyan]vcam start[/bold cyan].")


@app.command()
def start(
    content: str | None = typer.Option(None, "--content", "-c", help="Vidéo en boucle, image, 'screen' ou 'black'."),
    webcam: str | None = typer.Option(None, "--webcam", "-w", help="Webcam réelle (nom, index ou /dev/videoX)."),
    bg: bool = typer.Option(False, "--bg", help="Lance le moteur en arrière-plan (démon détaché)."),
    obs: bool = typer.Option(False, "--obs", help="Mode hybride : pilote la Virtual Camera et les scènes d'OBS via WebSocket."),
    width: int | None = typer.Option(None, "--width", help="Largeur de sortie (défaut: 1280)."),
    height: int | None = typer.Option(None, "--height", help="Hauteur de sortie (défaut: 720)."),
    fps: float | None = typer.Option(None, "--fps", help="FPS de sortie (défaut: 30)."),
    warm: bool | None = typer.Option(None, "--warm/--cold", help="Mode Warm (webcam chaude) ou Cold (LED éteinte au repos)."),
    backend: str | None = typer.Option(None, "--backend", help="Backend sortie : auto | obs | unitycapture | v4l2loopback."),
    device: str | None = typer.Option(None, "--device", help="Périphérique sortie (ex: /dev/video10 ou 'Unity Video Capture')."),
    hotkey: str | None = typer.Option(None, "--hotkey", "-k", help="Raccourci global de bascule (ex: ctrl+alt+4)."),
    initial: str = typer.Option("content", "--initial", help="Source initiale au démarrage : content | real | black."),
    no_hotkeys: bool = typer.Option(False, "--no-hotkeys", help="Désactive l'écoute des raccourcis globaux."),
    no_notify: bool = typer.Option(False, "--no-notify", help="Désactive les notifications bureau."),
    dummy: bool = typer.Option(False, "--dummy", help="Mode simulation sans pilote virtuel (pour tests)."),
    config: Path | None = typer.Option(None, "--config", help="Chemin vers un config.toml personnalisé."),
) -> None:
    """Démarre la caméra virtuelle (au premier plan ou en arrière-plan avec --bg)."""
    if bg:
        extra: list[str] = ["--initial", initial]
        if content is not None:
            extra.extend(["--content", content])
        if webcam is not None:
            extra.extend(["--webcam", webcam])
        if obs:
            extra.append("--obs")
        if width is not None:
            extra.extend(["--width", str(width)])
        if height is not None:
            extra.extend(["--height", str(height)])
        if fps is not None:
            extra.extend(["--fps", str(fps)])
        if warm is True:
            extra.append("--warm")
        elif warm is False:
            extra.append("--cold")
        if backend is not None:
            extra.extend(["--backend", backend])
        if device is not None:
            extra.extend(["--device", device])
        if hotkey is not None:
            extra.extend(["--hotkey", hotkey])
        if no_hotkeys:
            extra.append("--no-hotkeys")
        if no_notify:
            extra.append("--no-notify")
        if dummy:
            extra.append("--dummy")

        try:
            st = spawn_background_daemon(config_path=config, extra_args=extra)
        except Exception as exc:
            console.print(f"[bold red]Échec du démarrage en arrière-plan :[/bold red] {exc}")
            raise typer.Exit(code=1)

        out = st.get("output") or {}
        console.print(
            f"[bold green]VCam démarré en arrière-plan ![/bold green] "
            f"(PID {st.get('pid')}, sortie : {out.get('device')}, mode : {st.get('mode')})"
        )
        if sys.platform == "win32":
            console.print("Secours Windows · clic droit sur VCam près de l’horloge si activé. Vérifiez [cyan]vcam status[/cyan].")
        console.print("Commandes rapides : [cyan]vcam toggle[/cyan] · [cyan]vcam cam[/cyan] · [cyan]vcam content <fichier>[/cyan] · [cyan]vcam status[/cyan] · [cyan]vcam stop[/cyan]")
        return

    try:
        cfg = load_config(config)
        cfg = _apply_overrides(
            cfg,
            content=content,
            webcam=webcam,
            obs_mode=obs,
            width=width,
            height=height,
            fps=fps,
            warm=warm,
            backend=backend,
            device=device,
            no_notify=no_notify,
            hotkey_toggle=hotkey,
        )
    except Exception as exc:
        console.print(f"[bold red]Erreur de configuration :[/bold red] {exc}")
        raise typer.Exit(code=1)

    daemon = VCamDaemon(cfg, dummy_output=dummy, enable_hotkeys=not no_hotkeys)
    try:
        daemon.start(initial_slot=initial)
    except Exception as exc:
        console.print(f"[bold red]Impossible de démarrer vcam :[/bold red] {exc}")
        raise typer.Exit(code=1)

    try:
        _run_foreground_interactive(daemon)
    finally:
        daemon.stop()
        console.print("[dim]VCam arrêté proprement (webcam libérée).[/dim]")


@app.command(name="_serve", hidden=True)
def _serve(
    content: str | None = typer.Option(None, "--content"),
    webcam: str | None = typer.Option(None, "--webcam"),
    obs: bool = typer.Option(False, "--obs"),
    width: int | None = typer.Option(None, "--width"),
    height: int | None = typer.Option(None, "--height"),
    fps: float | None = typer.Option(None, "--fps"),
    warm: bool | None = typer.Option(None, "--warm/--cold"),
    backend: str | None = typer.Option(None, "--backend"),
    device: str | None = typer.Option(None, "--device"),
    hotkey: str | None = typer.Option(None, "--hotkey"),
    initial: str = typer.Option("content", "--initial"),
    no_hotkeys: bool = typer.Option(False, "--no-hotkeys"),
    no_notify: bool = typer.Option(False, "--no-notify"),
    dummy: bool = typer.Option(False, "--dummy"),
    config: Path | None = typer.Option(None, "--config"),
) -> None:
    """Commande interne exécutée par `vcam start --bg`."""
    cfg = load_config(config)
    _configure_logging(cfg.general.log_level)
    cfg = _apply_overrides(
        cfg,
        content=content,
        webcam=webcam,
        obs_mode=obs,
        width=width,
        height=height,
        fps=fps,
        warm=warm,
        backend=backend,
        device=device,
        no_notify=no_notify,
        hotkey_toggle=hotkey,
    )
    daemon = VCamDaemon(cfg, dummy_output=dummy, enable_hotkeys=not no_hotkeys)
    daemon.start(initial_slot=initial)
    try:
        daemon.wait_forever()
    finally:
        daemon.stop()


def _send_or_exit(cmd: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        return send_command(cmd, args)
    except DaemonNotRunningError as exc:
        console.print(f"[bold yellow]{exc}[/bold yellow]")
        raise typer.Exit(code=1)
    except IPCError as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1)


def _print_switch_feedback(st: dict[str, Any]) -> None:
    pending = st.get("pending_slot")
    slot = st.get("active_slot")
    src = (st.get("active_source") or {}).get("name", "-")
    if pending == "real":
        console.print("[bold yellow]→ Ouverture de la caméra réelle en cours (Mode Cold)...[/bold yellow]")
    elif slot == "real":
        console.print(f"[bold green]→ Caméra réelle active[/bold green] ({src})")
    elif slot == "black":
        console.print(f"[bold dim]→ Pause / Écran noir actif[/bold dim] ({src})")
    else:
        console.print(f"[bold cyan]→ Contenu projeté actif[/bold cyan] ({src})")


@app.command()
def rebind() -> None:
    """Redemande les raccourcis natifs Windows sans redémarrer la vidéo."""
    _send_or_exit("rebind")
    console.print("Réenregistrement demandé. Vérifiez [cyan]vcam status[/cyan] et testez la bascule.")


@app.command()
def toggle() -> None:
    """Bascule instantanément Contenu <-> Caméra réelle."""
    st = _send_or_exit("toggle")
    _print_switch_feedback(st)


@app.command()
def cam() -> None:
    """Passe directement sur la caméra réelle."""
    st = _send_or_exit("switch", {"slot": "real"})
    _print_switch_feedback(st)


@app.command(name="real", hidden=True)
def real_alias() -> None:
    """Alias de `vcam cam`."""
    cam()


@app.command()
def content(
    target: str | None = typer.Argument(
        None,
        help="Optionnel : nouveau fichier vidéo/image, 'screen', 'black' ou nom de scène OBS.",
    ),
) -> None:
    """Passe sur le contenu projeté (ou change de vidéo/image à chaud sans couper la réunion)."""
    args: dict[str, Any] = {"slot": "content"}
    if target is not None:
        args["target"] = target
    st = _send_or_exit("switch", args)
    _print_switch_feedback(st)


@app.command()
def black() -> None:
    """Affiche immédiatement un écran noir / carton de pause (et coupe la webcam en mode Cold)."""
    st = _send_or_exit("switch", {"slot": "black"})
    _print_switch_feedback(st)


@app.command()
def flip() -> None:
    """Inverse horizontalement (miroir) la source actuellement active."""
    st = _send_or_exit("flip")
    src = st.get("active_source") or {}
    state = "activé" if src.get("flip_horizontal") else "désactivé"
    console.print(f"[cyan]Flip horizontal {state}[/cyan] sur {src.get('name', '-')}")


@app.command()
def status() -> None:
    """Affiche l'état détaillé du moteur vcam en cours."""
    st = _send_or_exit("status")
    console.print(_render_status_panel(st))


@app.command()
def stop() -> None:
    """Arrête proprement le moteur vcam et libère la webcam."""
    _send_or_exit("stop")
    console.print("[bold green]Signal d'arrêt envoyé.[/bold green] Caméra libérée.")


def main() -> None:
    app()
