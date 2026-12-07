import pytest

from volt_sdk import AuthenticationError, AuthState, VoltError


def test_login_uses_password_stdin_and_preserves_spaces(fake_cli):
    fake_cli.reply(fake_cli.load("auth"))
    password = "  fixture password ♥  "
    with fake_cli.client() as volt:
        state = volt.login("--fixture-user", password)
    assert state.status == "signed_in"
    assert state.checked is True
    assert state.user.id == "9007199254740993"
    record = fake_cli.record()
    assert record["arguments"][-3:] == ["login", "--username=--fixture-user", "--password-stdin"]
    assert bytes.fromhex(record["stdin"]) == (password + "\n").encode("utf-8")
    assert all(password not in argument for argument in fake_cli.commands[0])


def test_login_without_credentials_supports_noauth_build(fake_cli):
    payload = fake_cli.load("auth")
    payload["data"]["status"] = "disabled"
    payload["data"]["checked"] = False
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        assert volt.login().status == "disabled"
    assert fake_cli.record()["arguments"][-1:] == ["login"]
    assert fake_cli.record()["stdin"] == ""


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("user", None),
        (None, "secret"),
        ("user", ""),
        ("user", "secret\nnext"),
        ("user", "secret\0"),
        ("user", "♥" * 6000),
        ("user", 123),
    ],
)
def test_invalid_credentials_fail_without_exposing_password_or_starting_cli(
    fake_cli, username, password
):
    with fake_cli.client() as volt, pytest.raises((TypeError, ValueError)) as caught:
        volt.login(username, password)
    assert "secret" not in str(caught.value)
    assert fake_cli.commands == []


def test_whoami_preserves_offline_state(fake_cli):
    payload = fake_cli.load("auth")
    payload["data"]["status"] = "offline"
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        assert volt.whoami().status == "offline"
    assert fake_cli.record()["arguments"][-1] == "whoami"


@pytest.mark.parametrize(
    ("command", "code", "exit_code", "state", "error_type"),
    [
        ("whoami", "SESSION_EXPIRED", 3, "expired", AuthenticationError),
        ("logout", "NETWORK_ERROR", 1, "signed_out", VoltError),
    ],
)
def test_auth_errors_retain_typed_resulting_local_state(
    fake_cli, command, code, exit_code, state, error_type
):
    data = {"status": state, "user": None, "checked": command == "whoami"}
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": code, "message": "Public error"},
        },
        exit_code=exit_code,
    )
    with fake_cli.client() as volt, pytest.raises(error_type) as caught:
        getattr(volt, command)()
    assert caught.value.data == data
    assert isinstance(caught.value.result, AuthState)
    assert caught.value.result.status == state
    assert len(fake_cli.commands) == 1


def test_logout_returns_the_shared_signed_out_state(fake_cli):
    payload = fake_cli.load("auth")
    payload["data"] = {"status": "signed_out", "user": None, "checked": False}
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        assert volt.logout().status == "signed_out"
