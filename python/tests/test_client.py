from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest

from volt_sdk import CliExecutionError, CliNotFoundError, Volt, VoltError, VoltTimeoutError
from volt_sdk import _process as process_module


def test_construction_and_context_entry_do_not_discover_or_launch(monkeypatch):
    def unexpected_discovery(candidate):
        pytest.fail("Construction must not discover or invoke the CLI")

    monkeypatch.setattr(process_module.shutil, "which", unexpected_discovery)
    with Volt():
        pass


def test_stopped_status_preserves_unknown_values(fake_cli):
    with fake_cli.client() as volt:
        status = volt.status()
    assert status.version == "1.2.3"
    assert status.channel == "staging"
    assert status.service.state == "stopped"
    assert status.service.info is None
    assert status.login.status == "unknown"
    assert status.login.user is None
    assert status.login.checked is False
    assert status.client_count is None
    assert status.paths.roblox_versions == Path("/volt/versions")
    assert fake_cli.record()["arguments"] == ["--json", "--no-input", "status"]
    assert fake_cli.record()["stdin"] == ""


def test_running_status_decodes_cached_identity(fake_cli):
    payload = fake_cli.load("status")
    payload["data"].update(
        service={"state": "running", "info": {"pid": 321}},
        login={
            "status": "offline",
            "checked": False,
            "user": {
                "id": "9007199254740993",
                "username": "fixture-user",
                "email": "fixture@example.invalid",
                "role": "user",
            },
        },
        clientCount=0,
    )
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        status = volt.status()
    assert status.service.info.pid == 321
    assert status.login.status == "offline"
    assert status.login.user.id == "9007199254740993"
    assert status.client_count == 0


def test_account_list_and_exact_lookup_decode_public_fields(fake_cli):
    payload = fake_cli.load("accounts")
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        accounts = volt.accounts.list()
        account = accounts[0]
        assert account.user_id == "18446744073709551614"
        assert account.display_name == "Player ♥"
        assert account.notes == "First line\nSecond line"
        assert account.last_launch_at_ms is None
        assert account.auto_relaunch is False
        assert account.assigned_private_server_id is None
        assert account.resource_usage.memory_bytes == 1048576
        assert account.resource_usage.cpu_percent_of_machine == 2.5
        assert account.resource_usage.memory_percent_of_machine is None
        fake_cli.reply({**payload, "data": {"account": payload["data"]["accounts"][0]}})
        assert volt.accounts.get(account.id) == account
    assert fake_cli.record()["arguments"][-3:] == ["accounts", "--", "saved-account"]


def test_clients_preserve_disconnected_and_nullable_identity(fake_cli):
    payload = fake_cli.load("clients")
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        clients = volt.clients.list()
        assert clients[0].user_id == "18446744073709551615"
        assert clients[1].state == "disconnected"
        assert clients[1].user_id is None
        assert clients[1].username is None
        fake_cli.reply({**payload, "data": {"client": payload["data"]["clients"][1]}})
        assert volt.clients.get("client-2") == clients[1]
    assert fake_cli.record()["arguments"][-3:] == ["clients", "--", "client-2"]


@pytest.mark.parametrize("resource", ["accounts", "clients"])
def test_empty_lists_are_successful(fake_cli, resource):
    fake_cli.reply({"schemaVersion": 1, "ok": True, "data": {resource: []}, "error": None})
    with fake_cli.client() as volt:
        assert getattr(volt, resource).list() == []


@pytest.mark.parametrize("identifier", ["import", "--help", "id with spaces & punctuation; ♥"])
def test_exact_account_ids_are_passed_as_a_single_positional_value(fake_cli, identifier):
    payload = fake_cli.load("accounts")
    account = payload["data"]["accounts"][0]
    account["id"] = identifier
    fake_cli.reply({**payload, "data": {"account": account}})
    with fake_cli.client() as volt:
        assert volt.accounts.get(identifier).id == identifier
    assert fake_cli.record()["arguments"][-3:] == ["accounts", "--", identifier]


@pytest.mark.parametrize("identifier", ["", "  ", "id\0suffix", 123, None])
@pytest.mark.parametrize("resource", ["accounts", "clients"])
def test_invalid_ids_fail_before_launch(fake_cli, identifier, resource):
    with fake_cli.client() as volt, pytest.raises((TypeError, ValueError)):
        getattr(volt, resource).get(identifier)
    assert fake_cli.commands == []


def test_path_discovery_happens_on_first_call(fake_cli, monkeypatch):
    candidates = []

    def discover(candidate):
        candidates.append(candidate)
        return sys.executable

    monkeypatch.setattr(process_module.shutil, "which", discover)
    with fake_cli.client(executable=None) as volt:
        assert candidates == []
        volt.status()
        volt.status()
    assert candidates == ["volt"]


def test_missing_explicit_executable_does_not_fall_back_to_path(tmp_path):
    with Volt(executable=tmp_path / "missing-volt.exe") as volt:
        with pytest.raises(CliNotFoundError) as caught:
            volt.status()
    assert caught.value.code == "CLI_NOT_FOUND"
    assert caught.value.exit_code is None


def test_missing_path_cli_has_actionable_error(monkeypatch):
    monkeypatch.setattr(process_module.shutil, "which", lambda candidate: None)
    with Volt() as volt, pytest.raises(CliNotFoundError, match="desktop package"):
        volt.status()


def test_spawn_errors_are_structured(monkeypatch):
    def fail_to_spawn(*arguments, **options):
        raise PermissionError("access denied")

    monkeypatch.setattr(process_module, "Popen", fail_to_spawn)
    with Volt(executable=Path(sys.executable)) as volt:
        with pytest.raises(CliExecutionError) as caught:
            volt.status()
    assert caught.value.code == "CLI_START_FAILED"


def test_configured_cwd_and_stderr_do_not_change_results(fake_cli, tmp_path):
    working_directory = tmp_path / "working folder ♥"
    working_directory.mkdir()
    fake_cli.reply(fake_cli.load("status"), stderr="diagnostic ♥\n" * 20000)
    with fake_cli.client(cwd=working_directory) as volt:
        assert volt.status().service.state == "stopped"
    assert Path(fake_cli.record()["cwd"]) == working_directory


@pytest.mark.parametrize(
    ("timeout", "expected"), [(0.0001, "1ms"), (1.25, "1250ms"), (86400, "86400000ms")]
)
def test_cli_request_timeout_is_serialized_in_milliseconds(fake_cli, timeout, expected):
    with fake_cli.client(timeout=timeout) as volt:
        volt.status()
    assert fake_cli.record()["arguments"] == [
        "--json",
        "--no-input",
        "--timeout",
        expected,
        "status",
    ]


@pytest.mark.parametrize(
    "timeout", [0, -1, float("nan"), float("inf"), 86401, 10**1000, True, "1s"]
)
def test_invalid_cli_timeouts_are_rejected(timeout):
    with pytest.raises((TypeError, ValueError)):
        Volt(timeout=timeout)


def test_subprocess_deadline_terminates_and_reaps_child(fake_cli):
    fake_cli.reply(fake_cli.load("status"), delay=30)
    with fake_cli.client(process_timeout=0.2) as volt:
        with pytest.raises(VoltTimeoutError) as caught:
            volt.status()
    assert caught.value.code == "PROCESS_TIMEOUT"
    assert len(fake_cli.children) == 1
    assert fake_cli.children[0].poll() is not None


def test_keyboard_interrupt_reaps_child_before_propagating(fake_cli, monkeypatch):
    native_communicate = subprocess.Popen.communicate
    interrupted = False

    def interrupt_once(child, *arguments, **options):
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise KeyboardInterrupt
        return native_communicate(child, *arguments, **options)

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupt_once)
    with fake_cli.client() as volt, pytest.raises(KeyboardInterrupt):
        volt.status()
    assert len(fake_cli.children) == 1
    assert fake_cli.children[0].poll() is not None


def test_close_is_idempotent_and_resources_cannot_reopen_client(fake_cli):
    volt = fake_cli.client()
    volt.close()
    volt.close()
    for request in [volt.status, volt.accounts.list, volt.clients.list, volt.__enter__]:
        with pytest.raises(VoltError) as caught:
            request()
        assert caught.value.code == "CLIENT_CLOSED"
    assert fake_cli.commands == []


def test_close_terminates_an_active_cli_child(fake_cli):
    fake_cli.reply(fake_cli.load("status"), delay=30)
    volt = fake_cli.client()
    failures = []

    def read_status():
        try:
            volt.status()
        except VoltError as error:
            failures.append(error)

    worker = threading.Thread(target=read_status, daemon=True)
    worker.start()
    try:
        assert fake_cli.started.wait(timeout=5)
    finally:
        volt.close()
        worker.join(timeout=5)
    assert not worker.is_alive()
    assert failures[0].code == "CLIENT_CLOSED"
    assert fake_cli.children[0].poll() is not None
