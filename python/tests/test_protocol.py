from __future__ import annotations

import pytest

from volt_sdk import (
    AuthenticationError,
    CliExecutionError,
    PartialFailureError,
    ProtocolError,
    TargetError,
    VoltCancelledError,
    VoltError,
    VoltTimeoutError,
)


@pytest.mark.parametrize(
    ("code", "exit_code", "exception"),
    [
        ("LOGIN_REQUIRED", 3, AuthenticationError),
        ("SESSION_EXPIRED", 3, AuthenticationError),
        ("INVALID_CREDENTIALS", 3, AuthenticationError),
        ("ACCOUNT_NOT_FOUND", 4, TargetError),
        ("CLIENT_NOT_READY", 4, TargetError),
        ("TIMEOUT", 5, VoltTimeoutError),
        ("PARTIAL_FAILURE", 6, PartialFailureError),
        ("CANCELLED", 130, VoltCancelledError),
        ("FUTURE_ERROR", 1, VoltError),
    ],
)
def test_error_envelopes_preserve_codes_state_and_diagnostics(fake_cli, code, exit_code, exception):
    data = {"results": [{"success": True}, {"success": False}], "status": "signed_out"}
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": code, "message": "Public message ♥"},
        },
        exit_code=exit_code,
        stderr="diagnostic only\n",
    )
    with fake_cli.client() as volt, pytest.raises(exception) as caught:
        volt.status()
    assert caught.value.code == code
    assert caught.value.exit_code == exit_code
    assert caught.value.data == data
    assert caught.value.stderr == "diagnostic only\n"
    assert str(caught.value) == "Public message ♥"
    assert len(fake_cli.commands) == 1  # Failures are not replayed.


@pytest.mark.parametrize("stdout", [b"", b"not json", b"\xff", b"{}\n{}", b"NaN"])
def test_invalid_success_output_raises_protocol_error(fake_cli, stdout):
    fake_cli.raw(stdout)
    with fake_cli.client() as volt, pytest.raises(ProtocolError) as caught:
        volt.status()
    assert caught.value.exit_code == 0
    assert caught.value.code == "INVALID_RESPONSE"


def test_unstructured_process_failure_preserves_exit_and_stderr(fake_cli):
    fake_cli.raw(b"", exit_code=17, stderr="could not load dependency ♥")
    with fake_cli.client() as volt, pytest.raises(CliExecutionError) as caught:
        volt.status()
    assert caught.value.exit_code == 17
    assert caught.value.stderr == "could not load dependency ♥"


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        (("schemaVersion",), True),
        (("ok",), 1),
        (("data",), []),
        (("data", "version"), 123),
        (("data", "clientCount"), True),
        (("data", "service", "info"), 1),
        (("data", "login", "checked"), "false"),
    ],
)
def test_malformed_envelope_or_model_is_rejected(fake_cli, path, replacement):
    payload = fake_cli.load("status")
    current = payload
    for key in path[:-1]:
        current = current[key]
    current[path[-1]] = replacement
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError):
        volt.status()


def test_required_fields_cannot_disappear(fake_cli):
    payload = fake_cli.load("status")
    del payload["data"]["service"]
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError, match="data.service"):
        volt.status()


def test_unsupported_schema_is_reported_clearly(fake_cli):
    payload = fake_cli.load("status")
    payload["schemaVersion"] = 2
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError) as caught:
        volt.status()
    assert caught.value.code == "UNSUPPORTED_SCHEMA"
    assert caught.value.data["schemaVersion"] == 2


@pytest.mark.parametrize("exit_code", [1, 4])
def test_success_envelope_requires_successful_exit(fake_cli, exit_code):
    fake_cli.reply(fake_cli.load("status"), exit_code=exit_code)
    with fake_cli.client() as volt, pytest.raises(ProtocolError):
        volt.status()


def test_success_envelope_requires_null_error(fake_cli):
    payload = fake_cli.load("status")
    payload["error"] = {"code": "BAD", "message": "unexpected"}
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError):
        volt.status()


def test_error_envelope_requires_nonzero_exit(fake_cli):
    fake_cli.reply(
        {"schemaVersion": 1, "ok": False, "data": None, "error": {"code": "BAD", "message": "bad"}}
    )
    with fake_cli.client() as volt, pytest.raises(ProtocolError):
        volt.status()


def test_additive_fields_and_status_values_are_supported(fake_cli):
    payload = fake_cli.load("status")
    payload["futureEnvelopeField"] = {"new": True}
    payload["data"]["futureField"] = 1
    payload["data"]["service"]["state"] = "future_state"
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        assert volt.status().service.state == "future_state"


def test_invalid_account_id_types_are_not_coerced(fake_cli):
    payload = fake_cli.load("accounts")
    payload["data"]["accounts"][0]["userId"] = 18446744073709551614
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError, match="userId"):
        volt.accounts.list()


@pytest.mark.parametrize("percentage", [True, "2.5", 10**1000])
def test_invalid_resource_numbers_raise_protocol_error(fake_cli, percentage):
    payload = fake_cli.load("accounts")
    payload["data"]["accounts"][0]["resourceUsage"]["cpuPercentOfMachine"] = percentage
    fake_cli.reply(payload)
    with fake_cli.client() as volt, pytest.raises(ProtocolError, match="cpuPercentOfMachine"):
        volt.accounts.list()
