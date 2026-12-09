import asyncio
from pathlib import Path

import pytest
from test_maintenance import JOB, _app, _helper, _progress, _success

from volt_sdk import Operation, VoltError, VoltTimeoutError


def test_invalid_snapshot_does_not_poison_later_async_operation_lookup(async_cli):
    invalid = Operation(JOB, "app", "waiting", status_executable=Path("relative-helper"))

    async def scenario():
        async with async_cli.client() as client:
            with pytest.raises(ValueError, match="status_executable"):
                await client.updates.status(invalid)
            async_cli.reply(async_cli.load("operation"))
            assert (await client.updates.status(JOB)).success

    async_cli.run_async(scenario())
    assert len(async_cli.commands) == 1


@pytest.mark.parametrize("asynchronous", [False, True])
def test_progress_accepts_sync_and_async_callbacks_in_order(async_cli, asynchronous):
    async_cli.reply(
        async_cli.load("operation"),
        steps=[
            ("stderr", _progress("queued", None), 0),
            ("stderr", _progress("running", 25), 0),
            ("stderr", _progress("succeeded", 100), 0),
        ],
    )

    async def scenario():
        owner = asyncio.current_task()
        samples = []

        def record(sample):
            assert asyncio.current_task() is owner
            samples.append(sample.percent)

        async def awaited(sample):
            await asyncio.sleep(0.01)
            record(sample)

        async with async_cli.client() as client:
            result = await client.files.install(on_progress=awaited if asynchronous else record)
        assert result.success
        assert samples == [None, 25, 100]

    async_cli.run_async(scenario())


@pytest.mark.parametrize("failure", ["callback", "cancellation", "deadline"])
def test_interrupted_install_cancels_observed_operation_and_never_replays(async_cli, failure):
    async_cli.raw(b"", steps=[("stderr", _progress(), 0), ("stdout", b"", 30)])

    async def scenario():
        observed = asyncio.Event()

        async def progress(sample):
            payload = async_cli.load("operation")
            payload["data"]["operation"].update(phase="cancelled", result=None)
            async_cli.reply(payload)
            observed.set()
            if failure == "callback":
                raise RuntimeError("callback failed")

        async with async_cli.client(process_timeout=0.8 if failure == "deadline" else 5) as client:
            task = asyncio.create_task(client.files.install(on_progress=progress))
            await asyncio.wait_for(observed.wait(), 5)
            if failure == "cancellation":
                task.cancel()
            error_type = {
                "callback": RuntimeError,
                "cancellation": asyncio.CancelledError,
                "deadline": VoltTimeoutError,
            }[failure]
            with pytest.raises(error_type) as caught:
                await task
            if failure == "deadline":
                assert caught.value.result.phase == "cancelled"
            assert client.updates._known[JOB].phase == "cancelled"
        assert [command[3:] for command in async_cli.commands] == [
            ["files", "install"],
            ["update", "cancel", "--", JOB],
        ]

    async_cli.run_async(scenario())


def test_async_callback_can_issue_another_request(async_cli):
    async_cli.reply(async_cli.load("operation"), steps=[("stderr", _progress(), 0)])

    async def scenario():
        async with async_cli.client() as client:

            async def progress(sample):
                payload = async_cli.load("operation")
                payload["data"]["operation"].update(phase="cancelling", result=None)
                async_cli.reply(payload)
                assert (await client.updates.cancel(sample.id)).phase == "cancelling"

            assert (await client.files.install(on_progress=progress)).success
        assert len(async_cli.commands) == 2

    async_cli.run_async(scenario())


def test_failed_cancellation_keeps_unknown_operation_outcome(async_cli):
    async_cli.raw(b"", steps=[("stderr", _progress(), 0), ("stdout", b"", 30)])

    async def scenario():
        def progress(sample):
            async_cli.raw(b"not json", exit_code=1)

        async with async_cli.client(process_timeout=0.8) as client:
            with pytest.raises(VoltTimeoutError) as caught:
                await client.roblox.install(on_progress=progress)
        assert caught.value.data == {"operationId": JOB, "outcome": "unknown"}
        assert caught.value.result is None
        assert len(async_cli.commands) == 2

    async_cli.run_async(scenario())


def test_async_wait_uses_saved_helper_without_main_cli_and_returns_failure(async_cli, tmp_path):
    helper = _helper(tmp_path)
    async_cli.reply_sequence(
        [
            _success({"operation": _app(helper, phase="installing")}),
            _success({"operation": _app(helper, phase="failed", error="install failed")}),
        ]
    )

    async def scenario():
        async with async_cli.client(executable=tmp_path / "missing-main.exe") as client:
            operation = Operation(JOB, "app", "waiting", status_executable=helper)
            result = await client.updates.wait(operation, poll_interval=0.01)
            assert result.finished and not result.success
            assert result.error.message == "install failed"

    async_cli.run_async(scenario())
    assert all(Path(command[0]) == helper for command in async_cli.commands)


def test_async_rollback_discovers_state_then_uses_helper(async_cli, tmp_path):
    helper = _helper(tmp_path)
    async_cli.reply_sequence(
        [
            _success({"operation": _app(helper, phase="failed", rollback="failed")}),
            _success({"operation": _app(helper, phase="failed", rollback="succeeded")}),
        ]
    )

    async def scenario():
        async with async_cli.client() as client:
            result = await client.updates.rollback(JOB)
            assert result.rollback == "succeeded"
            assert result.phase == "failed"

    async_cli.run_async(scenario())
    assert async_cli.commands[0][3:] == ["update", "status", "--", JOB]
    assert Path(async_cli.commands[1][0]) == helper
    assert async_cli.commands[1][3:] == ["update", "rollback", "--", JOB]


@pytest.mark.parametrize("action", ["cancel", "close", "timeout"])
def test_interrupted_polling_does_not_cancel_underlying_operation(async_cli, action):
    payload = async_cli.load("operation")
    payload["data"]["operation"].update(phase="running", result=None)
    async_cli.reply(payload, delay=30 if action == "timeout" else 0)

    async def scenario():
        client = async_cli.client()
        request = asyncio.create_task(
            client.updates.wait(JOB, timeout=0.2 if action == "timeout" else None, poll_interval=30)
        )
        await async_cli.wait_started()
        if action == "cancel":
            request.cancel()
        elif action == "close":
            # Wait until a status read has completed and polling is sleeping.
            await asyncio.sleep(0.3)
            await client.close()
        with pytest.raises(asyncio.CancelledError if action == "cancel" else VoltError) as caught:
            await asyncio.wait_for(request, 2)
        if action == "timeout":
            assert caught.value.code == "TIMEOUT"
        assert all(command[3:] == ["update", "status", "--", JOB] for command in async_cli.commands)

    async_cli.run_async(scenario())
