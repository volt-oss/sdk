import asyncio
import os
import shutil
from pathlib import Path

import pytest

from volt_sdk import AsyncVolt, CliExecutionError, VoltError
from volt_sdk._async_process import AsyncChild


@pytest.mark.parametrize("action", ["cancel", "close"])
def test_subprocess_created_during_interruption_is_reclaimed(async_cli, monkeypatch, action):
    async_cli.reply(async_cli.load("status"), delay=30)
    native_spawn = asyncio.create_subprocess_exec

    async def scenario():
        created, release = asyncio.Event(), asyncio.Event()

        async def paused_spawn(*arguments, **options):
            process = await native_spawn(*arguments, **options)
            created.set()
            await release.wait()
            return process

        monkeypatch.setattr(asyncio, "create_subprocess_exec", paused_spawn)
        client = async_cli.client()
        request = asyncio.create_task(client.status())
        await asyncio.wait_for(created.wait(), 5)
        closing = None
        try:
            if action == "cancel":
                request.cancel()
            else:
                closing = asyncio.create_task(client.close())
            await asyncio.sleep(0.02)
            assert not request.done()
        finally:
            release.set()
        if closing is not None:
            await closing
        with pytest.raises(asyncio.CancelledError if action == "cancel" else VoltError):
            await request
        assert async_cli.children[0].returncode is not None

    async_cli.run_async(scenario())


@pytest.mark.parametrize("cancel_close", [False, True])
def test_cancellation_waits_for_owned_cleanup_even_when_cancelled_again(
    async_cli, monkeypatch, cancel_close
):
    async_cli.reply(async_cli.load("status"), delay=30)
    finish = AsyncChild._finish_close

    async def scenario():
        cleaning, release = asyncio.Event(), asyncio.Event()

        async def paused_cleanup(child):
            cleaning.set()
            await release.wait()
            await finish(child)

        monkeypatch.setattr(AsyncChild, "_finish_close", paused_cleanup)
        client = async_cli.client()
        request = asyncio.create_task(client.status())
        await async_cli.wait_started()
        interrupted = asyncio.create_task(client.close()) if cancel_close else request
        if not cancel_close:
            interrupted.cancel()
        await asyncio.wait_for(cleaning.wait(), 5)
        try:
            interrupted.cancel()
            await asyncio.sleep(0.02)
            assert not interrupted.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await interrupted
        if cancel_close:
            with pytest.raises(VoltError) as caught:
                await request
            assert caught.value.code == "CLIENT_CLOSED"
        assert async_cli.children[0].returncode is not None

    async_cli.run_async(scenario())


def test_asyncio_timeout_preserves_cancellation_and_reaps_process(async_cli):
    async_cli.reply(async_cli.load("status"), delay=30)

    async def scenario():
        async with async_cli.client() as client:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.2):
                    await client.status()
            assert all(child.returncode is not None for child in async_cli.children)
            async_cli.reply(async_cli.load("status"))
            assert (await client.status()).version == "1.2.3"

    async_cli.run_async(scenario())


def test_unsupported_subprocess_event_loop_has_actionable_error(async_cli, monkeypatch):
    async def unsupported(*arguments, **options):
        raise NotImplementedError("subprocess transport")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unsupported)

    async def scenario():
        async with async_cli.client() as client:
            with pytest.raises(CliExecutionError, match="Proactor") as caught:
                await client.status()
            assert caught.value.code == "CLI_START_FAILED"
        assert not async_cli.children

    async_cli.run_async(scenario())


@pytest.mark.skipif(os.name != "nt", reason="Native Windows executable replacement")
def test_native_async_process_releases_executable_after_error(tmp_path):
    original, replacement = tmp_path / "volt fixture.exe", tmp_path / "replacement.exe"
    native = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
    if not native.is_file():
        pytest.skip("Windows whoami.exe is unavailable")
    assert original.resolve().parent == replacement.resolve().parent == tmp_path.resolve()
    shutil.copyfile(native, original)

    async def scenario():
        async with AsyncVolt(executable=original, process_timeout=5) as client:
            with pytest.raises(VoltError) as caught:
                await client.files.install()
            original.replace(replacement)
            replacement.replace(original)
            assert caught.value.code

    asyncio.run(scenario(), debug=True)
    assert original.is_file()
