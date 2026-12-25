"""Projection des états de raccourcis, sans accès au clavier ni au système."""

from __future__ import annotations

from collections.abc import Callable, Mapping

OBSERVATION_WARNINGS = {
    "timeout": "Enregistrement des raccourcis : délai dépassé, état non confirmé.",
    "inactive": "L'état des enregistrements n'est plus confirmé.",
    "unavailable": "État des enregistrements indisponible.",
}


def read_registration_status(
    read: Callable[[], tuple[dict[str, str], str | None]],
) -> tuple[dict[str, str], str | None]:
    """Lit une observation de statut ; les erreurs ne doivent jamais gêner le moteur."""
    try:
        observed, reason = read()
        if not isinstance(observed, dict):
            return {}, OBSERVATION_WARNINGS["unavailable"]
        states = {
            action: state
            for action, state in observed.items()
            if isinstance(action, str)
            and isinstance(state, str)
            and state in ("confirmed", "refused", "unverified")
        }
        warning = None if reason is None else OBSERVATION_WARNINGS.get(
            reason, OBSERVATION_WARNINGS["unavailable"]
        )
        if warning is not None:
            states = {
                action: "unverified" if state == "confirmed" else state
                for action, state in states.items()
            }
        return states, warning
    except Exception:
        return {}, OBSERVATION_WARNINGS["unavailable"]


def project_binding_report(
    configured: Mapping[str, Mapping[str, str]],
    observed: Mapping[str, str],
    *,
    disabled: bool,
    current: bool,
    generation: int | None = None,
    observation_generation: int | None = None,
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Distingue configuration, refus et résultat confirmé à l'instant observé."""
    current = current and generation == observation_generation
    states: dict[str, dict[str, str]] = {}
    confirmed: dict[str, str] = {}
    for action, entry in configured.items():
        state = entry["state"]
        key = "" if state == "invalid" else entry["key"]
        if disabled:
            state = "disabled"
        elif state not in ("disabled", "invalid"):
            result = observed.get(action)
            if current and result in ("confirmed", "refused"):
                state = result
            else:
                state = "unverified"
        states[action] = {"key": key, "state": state}
        if state == "confirmed":
            confirmed[action] = key
    return states, confirmed
