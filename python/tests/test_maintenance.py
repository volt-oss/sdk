import json
import os
import shutil
import threading
from pathlib import Path

import pytest

from volt_sdk import (
    Operation,
    PartialFailureError,
    ProtocolError,
    UpdateBatchResult,
    UpdateCheck,
    VoltError,
    VoltTimeoutError,
)

JOB = "e134b490-5a89-48db-81b5-ea24fa40e13d"


def _success(data):
    return {"schemaVersion": 1, "ok": True, "data": data, "error": None}


def _app(helper, **extra):
    return {
        "id": JOB,
        "target": "app",
        "phase": "waiting",
        "currentVersion": "1.0",
        "version": "2.0",
        "rollback": None,
        "error": None,
        "errorCode": None,
        "statusExecutable": str(helper),
        **extra,
    }


def _helper(tmp_path):
    helper = tmp_path / "saved helper ♥.exe"
    helper.write_bytes(b"fixture path; the spawn adapter runs a Python child instead")
    helper.chmod(0o755)
    return helper


def _progress(phase="running", percent=50):
    return (
        json.dumps(
            {
                "schemaVersion": 1,
                "type": "installation_progress",
                "id": JOB,
                "phase": phase,
                "progress": {"percent": percent},
            }
        )
        + "\n"
    ).encode()


def test_files_status_preserves_missing_versions_and_selected_path(fake_cli):
    fake_cli.reply(fake_cli.load("installation"))
    with fake_cli.client() as volt:
        status = volt.files.status()
    assert status.roblox.path == Path("/roblox/version-1")
    assert status.volt.missing_files == ["bin"]
    assert status.volt.file_statuses[1].version is None
    assert fake_cli.record()["arguments"][2:] == ["files"]


@pytest.mark.parametrize(
    ("resource", "action", "args", "command"),
    [
        ("files", "install", [], ["files", "install"]),
        ("files", "uninstall", [], ["files", "uninstall"]),
        ("files", "restore", [], ["files", "restore"]),
        ("roblox", "install", [], ["roblox", "install"]),
        ("roblox", "use", ["--folder ♥"], ["roblox", "use", "--", "--folder ♥"]),
        ("roblox", "launch", [], ["roblox", "launch"]),
    ],
)
def test_maintenance_actions_return_operation_and_typed_results(
    fake_cli, resource, action, args, command
):
    fake_cli.reply(fake_cli.load("operation"))
    with fake_cli.client() as volt:
        result = getattr(getattr(volt, resource), action)(*args)
    assert isinstance(result, Operation)
    assert result.finished is True
    assert result.success is True
    assert result.result.files[0].file_name == "dll"
    assert result.result.pid == 1234
    assert result.result.warnings[0].code == "STATUS_UNAVAILABLE"
    assert fake_cli.record()["arguments"][2:] == command


def test_restore_without_compatible_cache_is_success_without_changes(fake_cli):
    payload = fake_cli.load("operation")
    payload["data"]["operation"]["result"]["changed"] = False
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        result = volt.files.restore()
    assert result.success is True
    assert result.result.changed is False


def test_unknown_roblox_support_is_not_reported_as_false(fake_cli):
    selected = fake_cli.load("installation")["data"]["installation"]["roblox"]
    fake_cli.reply(
        _success(
            {
                "roblox": selected,
                "supported": None,
                "update": None,
                "checkError": {"code": "OFFLINE", "message": "Unavailable"},
            }
        )
    )
    with fake_cli.client() as volt:
        result = volt.roblox.status()
    assert result.supported is None
    assert result.check_error.code == "OFFLINE"


def test_install_progress_preserves_order_and_runs_on_calling_thread(fake_cli):
    payload = fake_cli.load("operation")
    fake_cli.reply(
        payload,
        steps=[
            ("stderr", _progress("queued", None), 0),
            ("stderr", _progress("running", 25), 0.03),
            ("stderr", _progress("succeeded", 100), 0.03),
        ],
    )
    samples = []
    owner = threading.get_ident()

    def progress(sample):
        assert threading.get_ident() == owner
        samples.append(sample)

    with fake_cli.client() as volt:
        result = volt.files.install(on_progress=progress)
    assert result.phase == "succeeded"
    assert [sample.percent for sample in samples] == [None, 25, 100]
    assert samples[0].id == JOB


def test_package_download_progress_keeps_unknown_percentage_and_ignores_diagnostics(fake_cli):
    fake_cli.reply(
        _success(
            {
                "check": {
                    "target": "app",
                    "currentVersion": "1.0",
                    "updateAvailable": False,
                    "version": None,
                    "notes": None,
                }
            }
        ),
        stderr='diagnostic\n{"type":{}}\n',
        steps=[
            ("stderr", b'{"schemaVersion":1,"type":"package_progress","percent":null}\n', 0),
            ("stderr", b'{"schemaVersion":1,"type":"package_progress","percent":75}\n', 0),
        ],
    )
    samples = []
    with fake_cli.client() as volt:
        result = volt.updates.apply(on_progress=samples.append)
    assert isinstance(result, UpdateCheck)
    assert [sample.percent for sample in samples] == [None, 75]
    assert all(sample.id is None for sample in samples)


@pytest.mark.parametrize("kind", ["files", "roblox"])
def test_update_checks_decode_public_target_details(fake_cli, kind):
    details = {
        "updateAvailable": True,
        "latestVersionHash": "version-2",
        "currentClientVersion": None,
        "futureField": [1, 2],
    }
    fake_cli.reply(_success({"check": {"target": kind, "details": details}}))
    with fake_cli.client() as volt:
        check = volt.updates.check(kind)
    assert check.target == kind
    assert check.update_available is True
    assert check.details == details
    assert fake_cli.record()["arguments"][2:] == ["update", kind, "--check"]


def test_app_check_never_turns_into_an_apply(fake_cli):
    fake_cli.reply(
        _success(
            {
                "check": {
                    "target": "app",
                    "currentVersion": "1.0",
                    "updateAvailable": True,
                    "version": "2.0",
                    "notes": "Release notes",
                }
            }
        )
    )
    with fake_cli.client() as volt:
        result = volt.updates.check()
    assert result.version == "2.0"
    assert result.notes == "Release notes"
    assert fake_cli.record()["arguments"][2:] == ["update", "--check"]


def test_update_all_preserves_order_skips_and_nested_operations_on_partial_failure(
    fake_cli, tmp_path
):
    helper = _helper(tmp_path)
    results = [
        {
            "target": "roblox",
            "success": False,
            "status": "failed",
            "data": None,
            "error": {"code": "INSTALL_FAILED", "message": "Failure"},
        },
        {
            "target": "files",
            "success": False,
            "status": "skipped",
            "message": "Roblox failed",
            "error": None,
        },
        {
            "target": "app",
            "success": True,
            "status": "updating",
            "error": None,
            "data": {"operation": _app(helper)},
        },
    ]
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": {"results": results},
            "error": {"code": "PARTIAL_FAILURE", "message": "Some updates failed"},
        },
        exit_code=6,
    )
    with fake_cli.client() as volt:
        with pytest.raises(PartialFailureError) as caught:
            volt.updates.apply("all")
        batch = caught.value.result
        assert isinstance(batch, UpdateBatchResult)
        assert [item.target for item in batch.results] == ["roblox", "files", "app"]
        assert batch.results[1].message == "Roblox failed"
        assert batch.results[2].operation.status_executable == helper
        assert caught.value.data["results"] == results
        fake_cli.reply(_success({"operation": _app(helper, phase="installing")}))
        volt.updates.status(JOB)
    assert Path(fake_cli.commands[1][0]) == helper


def test_check_all_returns_checks_without_installing(fake_cli):
    check = {
        "target": "app",
        "currentVersion": "1.0",
        "updateAvailable": False,
        "version": None,
        "notes": None,
    }
    fake_cli.reply(
        _success(
            {
                "results": [
                    {
                        "target": "app",
                        "success": True,
                        "status": "ok",
                        "error": None,
                        "data": {"check": check},
                    }
                ]
            }
        )
    )
    with fake_cli.client() as volt:
        result = volt.updates.check("all")
    assert result.success is True
    assert result.results[0].check.update_available is False
    assert fake_cli.record()["arguments"][2:] == ["update", "all", "--check"]


@pytest.mark.parametrize("target", ["files", "roblox"])
def test_apply_individual_update_delegates_one_cli_command(fake_cli, target):
    fake_cli.reply(fake_cli.load("operation"))
    with fake_cli.client() as volt:
        assert volt.updates.apply(target).success is True
    assert fake_cli.record()["arguments"][2:] == ["update", target]


def test_status_reads_failed_record_without_claiming_success(fake_cli):
    payload = fake_cli.load("operation")
    payload["data"]["operation"].update(
        phase="failed", result=None, error={"code": "INSTALL_FAILED", "message": "Failed"}
    )
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        result = volt.updates.status(JOB)
    assert result.finished is True
    assert result.success is False
    assert result.error.code == "INSTALL_FAILED"


def test_saved_helper_is_used_while_main_executable_is_missing(fake_cli, tmp_path):
    helper = _helper(tmp_path)
    fake_cli.reply(_success({"operation": _app(helper, phase="installing")}))
    operation = Operation(JOB, "app", "waiting", status_executable=helper)
    with fake_cli.client(executable=tmp_path / "missing-main.exe") as volt:
        assert volt.updates.status(operation).phase == "installing"
    assert Path(fake_cli.commands[0][0]) == helper
    assert fake_cli.record()["arguments"][2:] == ["update", "status", "--", JOB]


def test_helper_cache_survives_apply_and_switches_to_regular_cli_after_success(fake_cli, tmp_path):
    helper = _helper(tmp_path)
    fake_cli.reply_sequence(
        [
            _success({"operation": _app(helper)}),
            _success({"operation": _app(helper, phase="succeeded")}),
            _success({"operation": _app(helper, phase="succeeded")}),
        ]
    )
    with fake_cli.client() as volt:
        operation = volt.updates.apply()
        volt.updates.status(operation.id)
        volt.updates.status(operation.id)
    assert Path(fake_cli.commands[1][0]) == helper
    assert fake_cli.commands[2][0] == fake_cli.commands[0][0]


def test_missing_helper_only_falls_back_for_status_reads(fake_cli, tmp_path):
    helper = tmp_path / "missing-helper.exe"
    operation = Operation(JOB, "app", "waiting", status_executable=helper)
    fake_cli.reply(_success({"operation": _app(helper, phase="succeeded")}))
    with fake_cli.client() as volt:
        assert volt.updates.status(operation).success is True
    assert len(fake_cli.commands) == 1


def test_explicit_rollback_uses_saved_helper_and_preserves_original_failure(fake_cli, tmp_path):
    helper = _helper(tmp_path)
    operation = Operation(JOB, "app", "failed", rollback="failed", status_executable=helper)
    fake_cli.reply(
        _success(
            {
                "operation": _app(
                    helper,
                    phase="failed",
                    rollback="restored",
                    error="Original update failed",
                    errorCode="UPDATE_FAILED",
                )
            }
        )
    )
    with fake_cli.client() as volt:
        result = volt.updates.rollback(operation)
    assert result.rollback == "restored"
    assert result.success is False
    assert result.error.message == "Original update failed"
    assert Path(fake_cli.commands[0][0]) == helper
    assert fake_cli.record()["arguments"][2:] == ["update", "rollback", "--", JOB]


def test_package_cancellation_refusal_keeps_operation_state(fake_cli, tmp_path):
    helper = _helper(tmp_path)
    operation = Operation(JOB, "app", "installing", status_executable=helper)
    data = {"operation": _app(helper, phase="installing")}
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": data,
            "error": {"code": "CANNOT_CANCEL", "message": "Installer already started"},
        },
        exit_code=1,
    )
    with fake_cli.client() as volt, pytest.raises(VoltError) as caught:
        volt.updates.cancel(operation)
    assert caught.value.code == "CANNOT_CANCEL"
    assert caught.value.result.id == JOB
    assert len(fake_cli.commands) == 1


def test_cancel_can_return_still_cancelling_without_replaying_it(fake_cli):
    payload = fake_cli.load("operation")
    payload["data"]["operation"].update(phase="cancelling", result=None)
    fake_cli.reply(payload)
    with fake_cli.client() as volt:
        result = volt.updates.cancel(JOB)
    assert result.finished is False
    assert result.phase == "cancelling"
    assert len(fake_cli.commands) == 1


def test_wait_polls_and_returns_failed_terminal_operation(fake_cli):
    payload = fake_cli.load("operation")
    running = payload["data"]["operation"]
    running.update(phase="running", result=None)
    failed = {
        **running,
        "phase": "failed",
        "error": {"code": "INSTALL_FAILED", "message": "Failed"},
    }
    fake_cli.reply_sequence([_success({"operation": running}), _success({"operation": failed})])
    with fake_cli.client() as volt:
        result = volt.updates.wait(JOB, timeout=2, poll_interval=0.001)
    assert result.phase == "failed"
    assert all(command[3:5] == ["update", "status"] for command in fake_cli.commands)


def test_wait_deadline_bounds_status_request_and_does_not_cancel_operation(fake_cli):
    fake_cli.reply(fake_cli.load("operation"), delay=30)
    operation = Operation(JOB, "files", "running")
    with fake_cli.client() as volt, pytest.raises(VoltTimeoutError) as caught:
        volt.updates.wait(operation, timeout=0.15)
    assert caught.value.code == "TIMEOUT"
    assert caught.value.result.phase == "running"
    assert fake_cli.children[0].poll() is not None
    assert len(fake_cli.commands) == 1
    assert fake_cli.commands[0][3:5] == ["update", "status"]


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, RuntimeError])
def test_interrupting_progress_cancels_known_operation_after_reaping_cli(fake_cli, interrupt):
    payload = fake_cli.load("operation")
    fake_cli.reply(payload, steps=[("stderr", _progress(), 0), ("stdout", b"", 30)])

    def progress(sample):
        cancellation = fake_cli.load("operation")
        cancellation["data"]["operation"].update(phase="cancelled", result=None)
        fake_cli.reply(cancellation)
        raise interrupt("fixture interruption")

    with fake_cli.client() as volt, pytest.raises(interrupt):
        volt.files.install(on_progress=progress)
    assert all(child.poll() is not None for child in fake_cli.children)
    assert fake_cli.commands[1][3:] == ["update", "cancel", "--", JOB]


def test_install_process_deadline_requests_cleanup_and_keeps_known_state(fake_cli):
    running = fake_cli.load("operation")
    running["data"]["operation"].update(phase="running", result=None)
    fake_cli.reply(running, steps=[("stderr", _progress(), 0), ("stdout", b"", 30)])

    def progress(sample):
        cleanup = fake_cli.load("operation")
        cleanup["data"]["operation"].update(phase="cancelling", result=None)
        fake_cli.reply(cleanup)

    with fake_cli.client(process_timeout=1) as volt, pytest.raises(VoltTimeoutError) as caught:
        volt.files.install(on_progress=progress)
    assert caught.value.code == "PROCESS_TIMEOUT"
    assert caught.value.result.phase == "cancelling"
    assert len(fake_cli.commands) == 2


def test_native_install_failure_preserves_operation_without_extra_cancel(fake_cli):
    payload = fake_cli.load("operation")
    payload["ok"] = False
    payload["data"]["operation"].update(
        phase="cancelled", result=None, error={"code": "CANCELLED", "message": "Cancelled safely"}
    )
    payload["error"] = {"code": "TIMEOUT", "message": "Deadline exceeded; cleanup finished"}
    fake_cli.reply(payload, exit_code=5)
    with fake_cli.client() as volt, pytest.raises(VoltTimeoutError) as caught:
        volt.files.install()
    assert caught.value.result.phase == "cancelled"
    assert len(fake_cli.commands) == 1


def test_cleanup_failure_keeps_original_deadline_and_unknown_outcome(fake_cli):
    fake_cli.reply(
        fake_cli.load("operation"), steps=[("stderr", _progress(), 0), ("stdout", b"", 30)]
    )

    def progress(sample):
        fake_cli.reply(
            {
                "schemaVersion": 1,
                "ok": False,
                "data": None,
                "error": {"code": "SERVICE_UNAVAILABLE", "message": "Service restarted"},
            },
            exit_code=1,
        )

    with fake_cli.client(process_timeout=1) as volt, pytest.raises(VoltTimeoutError) as caught:
        volt.files.install(on_progress=progress)
    assert caught.value.code == "PROCESS_TIMEOUT"
    assert caught.value.data == {"operationId": JOB, "outcome": "unknown"}
    assert len(fake_cli.commands) == 2


def test_progress_callback_can_explicitly_cancel_its_operation(fake_cli):
    cancellation = fake_cli.load("operation")
    cancellation["data"]["operation"].update(phase="cancelled", result=None)
    response = {
        **cancellation,
        "ok": False,
        "error": {"code": "CANCELLED", "message": "Cancelled safely"},
    }
    fake_cli.reply(response, exit_code=130, steps=[("stderr", _progress(), 0)])
    cancelled = []
    with fake_cli.client() as volt:

        def progress(sample):
            fake_cli.reply(cancellation)
            cancelled.append(volt.updates.cancel(sample.id))

        with pytest.raises(VoltError) as caught:
            volt.files.install(on_progress=progress)
    assert cancelled[0].phase == "cancelled"
    assert caught.value.code == "CANCELLED"
    assert caught.value.result.phase == "cancelled"
    assert len(fake_cli.commands) == 2


def test_noncallable_progress_callback_is_rejected_before_launch(fake_cli):
    with fake_cli.client() as volt, pytest.raises(TypeError):
        volt.files.install(on_progress="print")
    assert fake_cli.commands == []


def test_interrupted_update_all_retains_skips_without_starting_more_updates(fake_cli):
    results = [
        {
            "target": "roblox",
            "success": False,
            "status": "failed",
            "data": {"operationId": JOB, "outcome": "unknown"},
            "error": {"code": "TIMEOUT", "message": "Outcome unknown"},
        },
        {
            "target": "files",
            "success": False,
            "status": "skipped",
            "error": None,
            "message": "Earlier operation interrupted",
        },
        {
            "target": "app",
            "success": False,
            "status": "skipped",
            "error": None,
            "message": "No package installer started",
        },
    ]
    fake_cli.reply(
        {
            "schemaVersion": 1,
            "ok": False,
            "data": {"results": results},
            "error": {"code": "TIMEOUT", "message": "Some updates did not complete"},
        },
        exit_code=5,
    )
    with fake_cli.client() as volt, pytest.raises(VoltTimeoutError) as caught:
        volt.updates.apply("all")
    assert isinstance(caught.value.result, UpdateBatchResult)
    assert caught.value.result.results[2].status == "skipped"
    assert caught.value.result.results[0].data["outcome"] == "unknown"
    assert len(fake_cli.commands) == 1


@pytest.mark.parametrize(
    ("method", "options", "arguments"),
    [
        ("status", {}, ["service"]),
        ("start", {}, ["service", "start"]),
        ("stop", {"wait": True}, ["service", "stop", "--wait"]),
    ],
)
def test_service_methods_return_shared_service_status(fake_cli, method, options, arguments):
    fake_cli.reply(_success({"state": "stopped", "service": None}))
    with fake_cli.client() as volt:
        result = getattr(volt.service, method)(**options)
    assert result.state == "stopped"
    assert result.info is None
    assert fake_cli.record()["arguments"][2:] == arguments


@pytest.mark.parametrize("target", ["desktop", "", None, 123])
def test_unknown_update_targets_fail_before_starting_cli(fake_cli, target):
    with fake_cli.client() as volt, pytest.raises((ValueError, TypeError)):
        volt.updates.apply(target)
    assert fake_cli.commands == []


def test_relative_helper_path_is_rejected_without_invoking_it(fake_cli):
    fake_cli.reply(_success({"operation": _app("helper.exe --bad-option")}))
    with fake_cli.client() as volt, pytest.raises(ProtocolError, match="statusExecutable"):
        volt.updates.apply()
    assert len(fake_cli.commands) == 1


def test_invalid_snapshot_does_not_poison_later_operation_lookup(fake_cli):
    invalid = Operation(JOB, "app", "waiting", status_executable=Path("relative-helper"))
    with fake_cli.client() as volt:
        with pytest.raises(ValueError, match="status_executable"):
            volt.updates.status(invalid)
        fake_cli.reply(fake_cli.load("operation"))
        assert volt.updates.status(JOB).success
    assert len(fake_cli.commands) == 1
    assert fake_cli.record()["arguments"][-4:] == ["update", "status", "--", JOB]


@pytest.mark.skipif(os.name != "nt", reason="Native Windows executable replacement")
def test_native_windows_executable_can_be_replaced_after_owned_process_cleanup(tmp_path):
    from volt_sdk import Volt

    # Invalid SDK flags make this disposable native program exit without any
    # Volt action. Keeping the exception alive also retains its process frames.
    native = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
    if not native.is_file():
        pytest.skip("Windows whoami.exe is unavailable")
    original = tmp_path / "volt fixture.exe"
    replacement = tmp_path / "replacement.exe"
    assert original.resolve().parent == tmp_path.resolve()
    assert replacement.resolve().parent == tmp_path.resolve()
    shutil.copyfile(native, original)
    with Volt(executable=original, process_timeout=5) as volt:
        with pytest.raises(VoltError) as caught:
            volt.files.install()
        original.replace(replacement)
        replacement.replace(original)
        assert caught.value.code
    assert original.is_file()
