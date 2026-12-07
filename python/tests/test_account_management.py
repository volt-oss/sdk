import json

import pytest

from volt_sdk import AccountImportResult, PartialFailureError


def test_cookie_import_uses_stdin_and_returns_counts(fake_cli):
    cookies = "fixture-cookie-1\nfixture-cookie-2\n"
    data = {"imported": 1, "updated": 1, "failed": []}
    fake_cli.reply({"schemaVersion": 1, "ok": True, "data": data, "error": None})
    with fake_cli.client() as volt:
        result = volt.accounts.import_data(cookies)
    assert isinstance(result, AccountImportResult)
    assert (result.imported, result.updated) == (1, 1)
    assert result.failed == []
    assert fake_cli.record()["arguments"][2:] == ["accounts", "import", "--stdin"]
    assert bytes.fromhex(fake_cli.record()["stdin"]) == cookies.encode("utf-8")
    assert all("fixture-cookie" not in argument for argument in fake_cli.commands[0])


def test_import_file_is_read_by_the_cli(fake_cli):
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": True,
            "error": None,
            "data": {"imported": 2, "updated": 0, "failed": []},
        }
    )
    with fake_cli.client() as volt:
        assert volt.accounts.import_file("--cookies ♥.txt").imported == 2
    assert fake_cli.record()["arguments"][2:] == ["accounts", "import", "--file=--cookies ♥.txt"]


def test_partial_import_keeps_typed_counts_and_failure_lines(fake_cli):
    data = {"imported": 1, "updated": 0, "failed": [{"line": 2, "reason": "Cookie rejected"}]}
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": "PARTIAL_FAILURE", "message": "Import partly succeeded"},
        },
        exit_code=6,
    )
    with fake_cli.client() as volt, pytest.raises(PartialFailureError) as caught:
        volt.accounts.import_data("fixture-cookie\ninvalid\n")
    assert isinstance(caught.value.result, AccountImportResult)
    assert caught.value.result.imported == 1
    assert caught.value.result.failed[0].line == 2
    assert caught.value.data == data
    assert caught.value.results == []
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("alias", '"Main"'),
        ("notes", "null"),
        ("group", ""),
        ("autoRelaunch", False),
        ("assignedPrivateServerId", None),
    ],
)
def test_account_set_patches_exactly_one_field_and_preserves_value_types(fake_cli, key, value):
    payload = fake_cli.load("accounts")
    account = payload["data"]["accounts"][0]
    fake_cli.reply({**payload, "data": {"account": account}})
    with fake_cli.client() as volt:
        assert volt.accounts.set("--saved", key, value).id == "saved-account"
    arguments = fake_cli.record()["arguments"]
    assert arguments[2:6] == ["accounts", "set", "--", "--saved"]
    assert arguments[6] == key
    assert json.loads(arguments[7]) == value
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize(
    ("command", "options", "arguments"),
    [
        (
            "check",
            {"accounts": ["saved", "saved", "other"]},
            ["accounts", "check", "--", "saved", "other"],
        ),
        ("check", {"all": True}, ["accounts", "check", "--all"]),
        ("remove", {"accounts": ["saved"]}, ["accounts", "remove", "--", "saved"]),
        ("remove", {"all": True}, ["accounts", "remove", "--all"]),
    ],
)
def test_account_check_and_remove_require_explicit_selections(
    fake_cli, command, options, arguments
):
    fake_cli.reply(fake_cli.load("batch"))
    with fake_cli.client() as volt:
        assert getattr(volt.accounts, command)(**options).results[0].success is True
    assert fake_cli.record()["arguments"][2:] == arguments


@pytest.mark.parametrize("command", ["check", "remove"])
def test_missing_account_selection_does_not_start_cli(fake_cli, command):
    with fake_cli.client() as volt, pytest.raises(ValueError):
        getattr(volt.accounts, command)()
    assert fake_cli.commands == []
