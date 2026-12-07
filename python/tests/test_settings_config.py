import json
from pathlib import Path

import pytest

from volt_sdk import VoltError


def _success(data):
    return {"schemaVersion": 1, "ok": True, "data": data, "error": None}


def _changes(**extra):
    return {
        "changedKeys": ["enableMultiInstance"],
        "relaunchRecommendedKeys": ["enableMultiInstance"],
        **extra,
    }


def test_settings_list_uses_cli_metadata_and_random_default_note(fake_cli):
    fake_cli.reply(fake_cli.load("settings"))
    with fake_cli.client() as volt:
        entries = volt.settings.list()
    assert entries[0].key == "enableMultiInstance"
    assert entries[0].value is False
    assert entries[0].relaunch_recommended is True
    assert entries[1].default is None
    assert "random" in entries[1].default_note
    assert entries[1].maximum == 4294967295


@pytest.mark.parametrize("value", [True, "false", None, [1, "2"], {"nested": 3}])
def test_settings_get_returns_native_json_values(fake_cli, value):
    fake_cli.reply(_success({"key": "monacoSyntax", "value": value}))
    with fake_cli.client() as volt:
        assert volt.settings.get("monacoSyntax") == value


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enableMultiInstance", True),
        ("memoryGuardLimitMb", -1),
        ("monacoColors.editor.background", "#123456"),
        ("monacoSyntax", "false"),
        ("monacoSyntax", "null"),
        ("monacoSyntax", {"rules": [1, False]}),
    ],
)
def test_setting_patches_preserve_json_types_and_dotted_names(fake_cli, key, value):
    fake_cli.reply(_success(_changes(key=key, value=value)))
    with fake_cli.client() as volt:
        result = volt.settings.set(key, value)
    assert result.value == value
    assert result.relaunch_recommended_keys == ["enableMultiInstance"]
    arguments = fake_cli.record()["arguments"]
    assert arguments[2:6] == ["settings", "set", "--", key]
    assert json.loads(arguments[6]) == value
    assert len(fake_cli.commands) == 1  # No read/merge/import or automatic relaunch.


@pytest.mark.parametrize("resource", ["settings", "config"])
def test_document_imports_use_stdin(fake_cli, resource):
    document = {
        "schemaVersion": 1,
        "settings": {"defaultPlaceId": "123"},
        "groups": [],
        "privateServers": [{"id": "server", "linkOrCode": "fixture-secret-code"}],
    }
    response = (
        _success(_changes(settings={"enableMultiInstance": True}))
        if resource == "settings"
        else fake_cli.load("configuration")
    )
    fake_cli.reply(response)
    with fake_cli.client() as volt:
        api = volt.settings if resource == "settings" else volt.accounts.config
        api.import_data(document)
    assert json.loads(bytes.fromhex(fake_cli.record()["stdin"])) == document
    assert fake_cli.record()["arguments"][-2:] == ["import", "--stdin"]
    assert all("fixture-secret-code" not in argument for argument in fake_cli.commands[0])


def test_settings_text_import_preserves_utf8_bom_and_newlines(fake_cli):
    document = '\ufeff{\n"enableMultiInstance":true\n}\n'
    fake_cli.reply(_success(_changes(settings={"enableMultiInstance": True})))
    with fake_cli.client() as volt:
        result = volt.settings.import_data(document)
    assert result.settings == {"enableMultiInstance": True}
    assert bytes.fromhex(fake_cli.record()["stdin"]) == document.encode("utf-8")


@pytest.mark.parametrize("resource", ["settings", "config"])
def test_file_imports_leave_revision_capture_and_reads_to_cli(fake_cli, resource):
    response = (
        _success(_changes(settings={}))
        if resource == "settings"
        else fake_cli.load("configuration")
    )
    fake_cli.reply(response)
    with fake_cli.client() as volt:
        api = volt.settings if resource == "settings" else volt.accounts.config
        api.import_file("--document ♥.json")
    assert fake_cli.record()["arguments"][-1] == "--file=--document ♥.json"
    assert fake_cli.record()["stdin"] == ""
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize("resource", ["settings", "config"])
def test_stale_imports_are_not_retried(fake_cli, resource):
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": None,
            "error": {"code": "STALE_STATE", "message": "Configuration changed"},
        },
        exit_code=1,
    )
    with fake_cli.client() as volt, pytest.raises(VoltError) as caught:
        api = volt.settings if resource == "settings" else volt.accounts.config
        api.import_data({})
    assert caught.value.code == "STALE_STATE"
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize("resource", ["settings", "config"])
def test_document_exports_return_plain_importable_objects(fake_cli, resource):
    document = {"schemaVersion": 1, "enableMultiInstance": True}
    response = (
        _success({"settings": document})
        if resource == "settings"
        else fake_cli.load("configuration")
    )
    fake_cli.reply(response)
    with fake_cli.client() as volt:
        api = volt.settings if resource == "settings" else volt.accounts.config
        exported = api.export()
    assert exported == response["data"]["settings" if resource == "settings" else "configuration"]


@pytest.mark.parametrize("resource", ["settings", "config"])
def test_export_file_returns_cli_path_and_redaction_state(fake_cli, resource):
    data = {"path": "/volt/export.json"}
    if resource == "config":
        data["secretsRedacted"] = True
    fake_cli.reply(_success(data))
    with fake_cli.client() as volt:
        api = volt.settings if resource == "settings" else volt.accounts.config
        result = api.export_file("relative backup.json")
    assert result.path == Path("/volt/export.json")
    assert result.secrets_redacted is (True if resource == "config" else None)
    assert "--file=relative backup.json" in fake_cli.record()["arguments"]


def test_settings_reset_requires_explicit_confirmation(fake_cli):
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": None,
            "error": {"code": "CONFIRMATION_REQUIRED", "message": "Confirm reset"},
        },
        exit_code=2,
    )
    with fake_cli.client() as volt:
        with pytest.raises(VoltError) as caught:
            volt.settings.reset()
        assert caught.value.code == "CONFIRMATION_REQUIRED"
        assert "--yes" not in fake_cli.record()["arguments"]
        fake_cli.reply(_success(_changes(settings={})))
        assert volt.settings.reset(confirm=True).settings == {}
    assert fake_cli.record()["arguments"][-3:] == ["settings", "reset", "--yes"]


@pytest.mark.parametrize("include_secrets", [False, True])
@pytest.mark.parametrize("method", ["get", "export", "export_file"])
def test_config_secret_inclusion_is_explicit(fake_cli, include_secrets, method):
    response = (
        _success({"path": "/backup.json", "secretsRedacted": not include_secrets})
        if method == "export_file"
        else fake_cli.load("configuration")
    )
    fake_cli.reply(response)
    with fake_cli.client() as volt:
        arguments = ["backup.json"] if method == "export_file" else []
        getattr(volt.accounts.config, method)(*arguments, include_secrets=include_secrets)
    assert ("--include-secrets" in fake_cli.record()["arguments"]) is include_secrets


def test_config_get_and_patch_keep_dotted_key_and_string_ids(fake_cli):
    key = "settings.defaultPlaceId"
    fake_cli.reply(_success({"key": key, "value": "18446744073709551615"}))
    with fake_cli.client() as volt:
        assert volt.accounts.config.get(key) == "18446744073709551615"
        fake_cli.reply(fake_cli.load("configuration"))
        result = volt.accounts.config.set(key, "18446744073709551615")
    assert result["secretsRedacted"] is True
    assert fake_cli.record()["arguments"][2:7] == ["accounts", "config", "set", "--", key]
    assert json.loads(fake_cli.record()["arguments"][7]) == "18446744073709551615"


def test_nonfinite_json_values_are_rejected_before_launch(fake_cli):
    with fake_cli.client() as volt, pytest.raises(ValueError):
        volt.settings.set("monacoSyntax", float("nan"))
    assert fake_cli.commands == []
