import pytest


def _success(data):
    return {"schemaVersion": 1, "ok": True, "data": data, "error": None}


CASES = [
    ("status", (), {}, "status"),
    ("login", ("user", "password"), {}, "auth"),
    ("logout", (), {}, "signed_out"),
    ("whoami", (), {}, "auth"),
    (
        "launch",
        (),
        {"accounts": ["id", "id"], "place_id": "123", "private_server": "none", "wait": True},
        "batch",
    ),
    ("relaunch", ("--id",), {"wait": True}, "batch"),
    ("wait", (), {"client": "--id"}, "ready"),
    ("run", ("print('♥')",), {"all": True}, "batch"),
    ("run_file", ("--file ♥.luau",), {"accounts": ["id"]}, "batch"),
    ("stop", (), {"clients": ["--id"]}, "batch"),
    ("stop", (), {"accounts": ["--id"], "wait": True}, "batch"),
    ("stop", (), {"clients": ["--id"], "wait": True}, "batch"),
    ("stop", (), {"all": True, "wait": True}, "batch"),
    ("stop", (), {"all": True, "wait": False}, "batch"),
    ("accounts.list", (), {}, "accounts"),
    ("accounts.get", ("import",), {}, "account"),
    ("accounts.import_data", ("fixture-cookie\n",), {}, "import"),
    ("accounts.import_file", ("--cookies.txt",), {}, "import"),
    ("accounts.check", (), {"all": True}, "batch"),
    ("accounts.set", ("id", "assignedPrivateServerId", None), {}, "account"),
    ("accounts.remove", (), {"accounts": ["id"]}, "batch"),
    ("clients.list", (), {}, "clients"),
    ("clients.get", ("--id",), {}, "client"),
    ("settings.list", (), {}, "settings"),
    ("settings.get", ("monacoSyntax",), {}, "value"),
    ("settings.set", ("monacoSyntax", "false"), {}, "setting_changes"),
    ("settings.import_data", ({"enableMultiInstance": True},), {}, "changes"),
    ("settings.import_file", ("--settings.json",), {}, "changes"),
    ("settings.export", (), {}, "settings"),
    ("settings.export_file", ("output.json",), {}, "export"),
    ("settings.reset", (), {"confirm": True}, "changes"),
    ("accounts.config.get", (), {"include_secrets": True}, "configuration"),
    ("accounts.config.get", ("settings.defaultPlaceId",), {}, "value"),
    ("accounts.config.set", ("settings.defaultPlaceId", "123"), {}, "configuration"),
    ("accounts.config.import_data", ({"settings": {}},), {}, "configuration"),
    ("accounts.config.import_file", ("config.json",), {}, "configuration"),
    ("accounts.config.export", (), {}, "configuration"),
    ("accounts.config.export_file", ("config.json",), {"include_secrets": True}, "config_export"),
    ("files.status", (), {}, "installation"),
    ("files.install", (), {}, "operation"),
    ("files.uninstall", (), {}, "operation"),
    ("files.restore", (), {}, "operation"),
    ("roblox.status", (), {}, "roblox"),
    ("roblox.install", (), {}, "operation"),
    ("roblox.use", ("--roblox folder",), {}, "operation"),
    ("roblox.launch", (), {}, "operation"),
    ("service.status", (), {}, "service"),
    ("service.start", (), {}, "service"),
    ("service.stop", (), {"wait": True}, "service"),
    ("updates.check", (), {}, "check"),
    ("updates.check", ("files",), {}, "file_check"),
    ("updates.check", ("all",), {}, "update_batch"),
    ("updates.apply", (), {}, "check"),
    ("updates.apply", ("files",), {}, "operation"),
    ("updates.apply", ("all",), {}, "update_batch"),
    ("updates.status", ("id",), {}, "operation"),
    ("updates.cancel", ("id",), {}, "operation"),
]


def _payload(fixture, kind):
    if kind in {
        "status",
        "auth",
        "accounts",
        "clients",
        "batch",
        "settings",
        "configuration",
        "operation",
        "installation",
    }:
        return fixture.load(kind)
    if kind == "signed_out":
        return _success({"status": "signed_out", "user": None, "checked": False})
    if kind == "ready":
        return _success(
            {"status": "connected", "accountId": None, "clientId": "client", "pid": None}
        )
    if kind in {"account", "client"}:
        return _success({kind: fixture.load(kind + "s")["data"][kind + "s"][0]})
    if kind == "import":
        return _success({"imported": 1, "updated": 0, "failed": []})
    if kind == "value":
        return _success({"key": "a-key", "value": "false"})
    if kind in {"changes", "setting_changes"}:
        data = {"changedKeys": ["monacoSyntax"], "relaunchRecommendedKeys": []}
        data.update(
            {"key": "monacoSyntax", "value": "false"}
            if kind == "setting_changes"
            else {"settings": {}}
        )
        return _success(data)
    if kind in {"export", "config_export"}:
        return _success(
            {
                "path": "/output.json",
                **({"secretsRedacted": False} if kind == "config_export" else {}),
            }
        )
    if kind == "roblox":
        return _success(
            {
                "roblox": fixture.load("installation")["data"]["installation"]["roblox"],
                "supported": None,
                "update": None,
                "checkError": None,
            }
        )
    if kind == "service":
        return _success({"state": "running", "service": {"pid": 1234}})
    check = {
        "target": "app",
        "updateAvailable": False,
        "currentVersion": "1",
        "version": None,
        "notes": None,
    }
    if kind == "check":
        return _success({"check": check})
    if kind == "file_check":
        return _success({"check": {"target": "files", "details": {"updateAvailable": True}}})
    if kind == "update_batch":
        return _success(
            {
                "results": [
                    {
                        "target": "app",
                        "success": True,
                        "status": "ok",
                        "data": {"check": check},
                        "error": None,
                    }
                ]
            }
        )
    raise AssertionError(kind)


def _method(client, path):
    for name in path.split("."):
        client = getattr(client, name)
    return client


@pytest.mark.parametrize(
    ("path", "args", "options", "payload_kind"), CASES, ids=[case[0] for case in CASES]
)
def test_async_calls_match_sync_results_arguments_and_stdin(
    fake_cli, async_cli, path, args, options, payload_kind
):
    payload = _payload(fake_cli, payload_kind)
    fake_cli.reply(payload)
    with fake_cli.client() as synchronous:
        expected = _method(synchronous, path)(*args, **options)
    request = fake_cli.record()
    command = fake_cli.commands[-1]
    async_cli.reply(payload)

    async def scenario():
        async with async_cli.client() as asynchronous:
            result = await _method(asynchronous, path)(*args, **options)
        assert result == expected
        assert async_cli.record()["arguments"] == request["arguments"]
        assert async_cli.record()["stdin"] == request["stdin"]
        assert async_cli.commands[-1] == command

    async_cli.run_async(scenario())
