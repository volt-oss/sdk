from pathlib import Path

import pytest

from volt_sdk import BatchResult, PartialFailureError, TargetError, VoltTimeoutError


def test_launch_overrides_and_duplicate_ids_use_one_command(fake_cli):
    payload = fake_cli.load("batch")
    payload["data"]["results"][0].update(status="connected", pid=1234)
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        result = volt.launch(
            accounts=["account-1", "account-1", "--account-2"],
            place_id="123456",
            private_server="none",
            wait=True,
        )
    assert isinstance(result, BatchResult)
    assert result.success is True
    assert result.results[0].pid == 1234
    assert fake_cli.record()["arguments"][2:] == [
        "launch",
        "--wait",
        "--place=123456",
        "--private-server=none",
        "--",
        "account-1",
        "--account-2",
    ]
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize(
    ("command", "options", "arguments"),
    [
        ("launch", {"all": True}, ["launch", "--all"]),
        (
            "relaunch",
            {"account_id": "--saved", "wait": True},
            ["relaunch", "--wait", "--", "--saved"],
        ),
        ("stop", {"accounts": ["saved"]}, ["stop", "--", "saved"]),
        ("stop", {"clients": ["--client", "--client"]}, ["stop", "--client=--client"]),
        ("stop", {"all": True}, ["stop", "--all"]),
        ("stop", {"all": True, "wait": False}, ["stop", "--all"]),
        (
            "stop",
            {"accounts": ["--saved"], "wait": True},
            ["stop", "--wait", "--", "--saved"],
        ),
        (
            "stop",
            {"clients": ["--client", "--client"], "wait": True},
            ["stop", "--wait", "--client=--client"],
        ),
        ("stop", {"all": True, "wait": True}, ["stop", "--wait", "--all"]),
    ],
)
def test_account_and_client_action_routing(fake_cli, command, options, arguments):
    fake_cli.reply(fake_cli.load("batch"))
    with fake_cli.client() as volt:
        assert getattr(volt, command)(**options).results[0].success is True
    assert fake_cli.record()["arguments"][2:] == arguments


@pytest.mark.parametrize(
    ("selection", "arguments"),
    [
        ({"account": "saved"}, ["wait", "--", "saved"]),
        ({"client": "--client"}, ["wait", "--client=--client"]),
    ],
)
def test_wait_returns_connection_readiness_without_launching(fake_cli, selection, arguments):
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": True,
            "error": None,
            "data": {"status": "connected", "accountId": None, "clientId": "client-1", "pid": None},
        }
    )
    with fake_cli.client() as volt:
        ready = volt.wait(**selection)
    assert ready.status == "connected"
    assert ready.account_id is None
    assert ready.client_id == "client-1"
    assert fake_cli.record()["arguments"][2:] == arguments


def test_run_source_uses_utf8_stdin_and_explicit_clients(fake_cli):
    fake_cli.reply(fake_cli.load("batch"))
    source = "print('♥')\n" * 20000
    with fake_cli.client() as volt:
        result = volt.run(source, clients=["client-1", "client-1", "--client-2"])
    assert result.results[0].status == "sent"
    assert fake_cli.record()["arguments"][2:] == [
        "run",
        "--stdin",
        "--client=client-1",
        "--client=--client-2",
    ]
    assert bytes.fromhex(fake_cli.record()["stdin"]) == source.encode("utf-8")


@pytest.mark.parametrize(
    ("selection", "arguments"),
    [
        ({"accounts": ["saved"]}, ["run", "--stdin", "--account=saved"]),
        ({"all": True}, ["run", "--stdin", "--all"]),
    ],
)
def test_source_targets_are_explicit(fake_cli, selection, arguments):
    fake_cli.reply(fake_cli.load("batch"))
    with fake_cli.client() as volt:
        volt.run("print(42)", **selection)
    assert fake_cli.record()["arguments"][2:] == arguments


def test_run_file_leaves_relative_path_resolution_to_cli(fake_cli, tmp_path):
    fake_cli.reply(fake_cli.load("batch"))
    with fake_cli.client(cwd=tmp_path) as volt:
        volt.run_file(Path("--script ♥.luau"), accounts=["saved"])
    assert fake_cli.record()["arguments"][2:] == ["run", "--account=saved", "--", "--script ♥.luau"]
    assert fake_cli.record()["stdin"] == ""


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"accounts": []},
        {"accounts": "saved"},
        {"accounts": ["a"], "clients": ["c"]},
        {"all": True, "accounts": ["a"]},
        {"all": "yes"},
        {"clients": [123]},
        {"clients": [""]},
    ],
)
def test_invalid_script_selections_never_launch(fake_cli, options):
    with fake_cli.client() as volt, pytest.raises((TypeError, ValueError)):
        volt.run("print(42)", **options)
    assert fake_cli.commands == []


@pytest.mark.parametrize("method", ["launch", "stop"])
def test_empty_account_actions_do_not_default_to_all(fake_cli, method):
    with fake_cli.client() as volt, pytest.raises(ValueError):
        getattr(volt, method)()
    assert fake_cli.commands == []


@pytest.mark.parametrize("wait", [1, "yes", None])
def test_stop_rejects_invalid_wait_before_starting_cli(fake_cli, wait):
    with fake_cli.client() as volt, pytest.raises(TypeError):
        volt.stop(all=True, wait=wait)
    assert fake_cli.commands == []


@pytest.mark.parametrize("selection", [{}, {"account": "a", "client": "c"}])
def test_wait_requires_exactly_one_target(fake_cli, selection):
    with fake_cli.client() as volt, pytest.raises(ValueError):
        volt.wait(**selection)
    assert fake_cli.commands == []


def test_partial_failure_keeps_every_typed_outcome(fake_cli):
    payload = fake_cli.load("batch")
    payload["ok"] = False
    payload["error"] = {"code": "PARTIAL_FAILURE", "message": "Some targets failed"}
    payload["data"]["results"].append(
        {
            "accountId": "missing",
            "success": False,
            "error": {"code": "ACCOUNT_NOT_FOUND", "message": "Missing"},
        }
    )
    fake_cli.reply(payload, exit_code=6)
    with fake_cli.client() as volt, pytest.raises(PartialFailureError) as caught:
        volt.run("print(42)", accounts=["saved", "missing"])
    error = caught.value
    assert isinstance(error.result, BatchResult)
    assert error.result.success is False
    assert error.results[0].status == "sent"
    assert error.results[1].status is None
    assert error.results[1].error.code == "ACCOUNT_NOT_FOUND"
    assert error.data == payload["data"]
    assert len(fake_cli.commands) == 1


def test_all_failed_targets_keep_their_results_on_target_error(fake_cli):
    data = {
        "results": [
            {
                "success": False,
                "accountId": "missing",
                "error": {"code": "ACCOUNT_NOT_FOUND", "message": "Missing"},
            }
        ]
    }
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": "ACCOUNT_NOT_FOUND", "message": "Missing"},
        },
        exit_code=4,
    )
    with fake_cli.client() as volt, pytest.raises(TargetError) as caught:
        volt.launch(accounts=["missing"])
    assert caught.value.result.results[0].account_id == "missing"


@pytest.mark.parametrize("command", ["launch", "stop"])
def test_action_timeout_preserves_results_and_does_not_retry(fake_cli, command):
    data = {
        "results": [
            {
                "success": False,
                "accountId": "saved",
                "error": {"code": "TIMEOUT", "message": "Confirmation timed out"},
            }
        ]
    }
    if command == "launch":
        data["results"][0]["outcomeUnknown"] = True
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": "TIMEOUT", "message": "Confirmation timed out"},
        },
        exit_code=5,
    )
    with fake_cli.client() as volt, pytest.raises(VoltTimeoutError) as caught:
        getattr(volt, command)(accounts=["saved"], wait=True)
    result = caught.value.result.results[0]
    assert result.account_id == "saved"
    assert result.error.code == "TIMEOUT"
    assert result.outcome_unknown is (True if command == "launch" else None)
    assert len(fake_cli.commands) == 1
