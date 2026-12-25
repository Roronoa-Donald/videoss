"""Projection de données : aucun accès clavier, caméra ou réseau."""

import json

from vcam.hotkey_reporting import project_binding_report, read_registration_status


def test_partial_observation_and_closed_states() -> None:
    configured = {
        "action-a": {"key": "a", "state": "unverified"},
        "action-b": {"key": "b", "state": "unverified"},
        "action-c": {"key": "c", "state": "unverified"},
    }
    observed, warning = read_registration_status(
        lambda: ({"action-a": "confirmed", "action-b": "refused", "action-c": "unknown"}, None)
    )
    states, bindings = project_binding_report(
        configured, observed, disabled=False, current=True
    )
    assert warning is None
    assert states == {
        "action-a": {"key": "a", "state": "confirmed"},
        "action-b": {"key": "b", "state": "refused"},
        "action-c": {"key": "c", "state": "unverified"},
    }
    assert bindings == {"action-a": "a"}
    assert json.loads(json.dumps(states)) == states
    assert configured["action-a"]["state"] == "unverified"


def test_timeout_and_unknown_observation_are_not_confirmations() -> None:
    configured = {"action-a": {"key": "a", "state": "unverified"}}
    observed, warning = read_registration_status(lambda: ({}, "timeout"))
    states, bindings = project_binding_report(
        configured, observed, disabled=False, current=True
    )
    assert states == configured
    assert not bindings
    assert warning and "délai dépassé" in warning


def test_old_observation_cannot_affect_a_new_report() -> None:
    configured = {
        "action-a": {"key": "a", "state": "unverified"},
        "action-b": {"key": "b", "state": "unverified"},
    }
    states, bindings = project_binding_report(
        configured, {"action-a": "confirmed", "action-b": "refused"},
        disabled=False, current=False
    )
    assert states == configured
    assert not bindings


def test_disabled_report_does_not_reuse_confirmation() -> None:
    configured = {"action-a": {"key": "a", "state": "unverified"}}
    states, bindings = project_binding_report(
        configured, {"action-a": "confirmed"}, disabled=True, current=True
    )
    assert states == {"action-a": {"key": "a", "state": "disabled"}}
    assert not bindings


def test_invalid_and_disabled_configuration_are_not_registered() -> None:
    configured = {
        "action-a": {"key": "invalid", "state": "invalid"},
        "action-b": {"key": "", "state": "disabled"},
    }
    states, bindings = project_binding_report(
        configured, {"action-a": "confirmed"}, disabled=False, current=True
    )
    assert states == {
        "action-a": {"key": "", "state": "invalid"},
        "action-b": {"key": "", "state": "disabled"},
    }
    assert not bindings


def test_observation_error_is_generic() -> None:
    def broken_observation():
        raise RuntimeError("internal diagnostic")

    assert read_registration_status(broken_observation) == (
        {},
        "État des enregistrements indisponible.",
    )
    assert read_registration_status(lambda: ({}, "internal diagnostic")) == (
        {},
        "État des enregistrements indisponible.",
    )


def test_warning_prevents_a_contradictory_confirmation() -> None:
    configured = {
        "action-a": {"key": "a", "state": "unverified"},
        "action-b": {"key": "b", "state": "unverified"},
    }
    for reason in ("timeout", "inactive", "unavailable", "unknown"):
        observed, warning = read_registration_status(
            lambda: ({"action-a": "confirmed", "action-b": "refused"}, reason)
        )
        states, bindings = project_binding_report(
            configured, observed, disabled=False, current=True
        )
        assert warning
        assert states == {
            "action-a": {"key": "a", "state": "unverified"},
            "action-b": {"key": "b", "state": "refused"},
        }
        assert not bindings


def test_changed_generation_cannot_mix_an_old_observation_with_new_key() -> None:
    configured = {"action-a": {"key": "new-key", "state": "unverified"}}
    states, bindings = project_binding_report(
        configured, {"action-a": "confirmed"}, disabled=False, current=True,
        generation=2, observation_generation=1,
    )
    assert states == configured
    assert not bindings


def test_invalid_key_is_never_returned_verbatim() -> None:
    configured = {"action-a": {"key": "private-invalid-input", "state": "invalid"}}
    states, bindings = project_binding_report(
        configured, {"action-a": "confirmed"}, disabled=False, current=True
    )
    assert states == {"action-a": {"key": "", "state": "invalid"}}
    assert not bindings
