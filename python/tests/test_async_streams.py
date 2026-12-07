import asyncio
import json

import pytest

from volt_sdk import AsyncStream, LogEntry, ProtocolError, UnknownEvent, VoltTimeoutError


def _line(data):
    return (
        json.dumps(
            {"schemaVersion": 1, "ok": True, "data": data, "error": None}, ensure_ascii=False
        )
        + "\n"
    ).encode()


def _log(content="♥ first\nsecond"):
    return {
        "type": "log",
        "timestampMs": 1,
        "clientId": "client",
        "accountId": None,
        "severity": "log",
        "content": content,
    }


def _live(fixture, data):
    fixture.raw(b"", steps=[("stdout", _line(data), 0), ("stdout", b"", 30)])


def test_async_stream_factory_is_lazy_and_closing_unstarted_stream_does_not_spawn(async_cli):
    client = async_cli.client()
    stream = client.events()
    assert isinstance(stream, AsyncStream)
    assert not stream.closed
    assert not async_cli.commands

    async def scenario():
        await stream.close()
        await stream.close()
        assert [value async for value in stream] == []
        assert not async_cli.commands

    async_cli.run_async(scenario())


def test_async_for_starts_stream_and_explicit_context_closes_early(async_cli):
    _live(async_cli, _log())

    async def scenario():
        async with async_cli.client() as client:
            async with client.logs.follow(client="--client", tail=0) as stream:
                async for record in stream:
                    assert isinstance(record, LogEntry)
                    assert record.content == "♥ first\nsecond"
                    assert async_cli.children[0].returncode is None
                    break
            assert stream.closed
            assert async_cli.children[0].returncode is not None

    async_cli.run_async(scenario())
    assert async_cli.record()["arguments"][2:] == [
        "logs",
        "--client=--client",
        "--tail=0",
        "--follow",
    ]


def test_fragmented_utf8_large_messages_and_unknown_events(async_cli):
    record = _line(_log("♥" * 100000 + "\nend"))
    async_cli.raw(
        b"",
        steps=[
            ("stdout", record[:47], 0),
            ("stdout", record[47:80], 0),
            ("stdout", record[80:], 0),
            ("stdout", _line({"type": "future_event", "x": 1}), 0),
        ],
    )

    async def scenario():
        async with async_cli.client() as client, client.events() as stream:
            values = [value async for value in stream]
        assert values[0].content == "♥" * 100000 + "\nend"
        assert isinstance(values[1], UnknownEvent)
        assert values[1].data == {"type": "future_event", "x": 1}
        assert stream.closed

    async_cli.run_async(scenario())


def test_async_stream_forwards_refresh_notifications_in_order(async_cli):
    async_cli.raw(
        b"".join(
            _line({"type": kind, "timestampMs": index})
            for index, kind in enumerate(["refresh", "logs_truncated", "logs_cleared", "stopping"])
        )
    )

    async def scenario():
        async with async_cli.client() as client, client.events() as stream:
            assert [record.type async for record in stream] == [
                "refresh",
                "logs_truncated",
                "logs_cleared",
                "stopping",
            ]

    async_cli.run_async(scenario())


def test_async_client_close_releases_multiple_streams_and_pending_next(async_cli):
    _live(async_cli, _log())

    async def scenario():
        client = async_cli.client()
        first, second = client.events(), client.events()
        assert (await anext(first)).type == "log"
        assert (await anext(second)).type == "log"
        pending = asyncio.create_task(anext(first))
        await asyncio.sleep(0)
        await client.close()
        with pytest.raises(StopAsyncIteration):
            await pending
        assert first.closed and second.closed

    async_cli.run_async(scenario())


def test_cancelling_anext_closes_subscription_without_closing_client(async_cli):
    _live(async_cli, _log())

    async def scenario():
        async with async_cli.client() as client:
            stream = client.events()
            await anext(stream)
            pending = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert stream.closed
            assert async_cli.children[0].returncode is not None
            async_cli.reply(async_cli.load("status"))
            assert (await client.status()).version == "1.2.3"

    async_cli.run_async(scenario())


def test_full_async_queue_can_be_closed_without_pending_tasks(async_cli):
    async_cli.raw(_line(_log()) * 5000)

    async def scenario():
        async with async_cli.client() as client:
            stream = client.events()
            await anext(stream)
            await stream.close()
            assert stream.closed

    async_cli.run_async(scenario())


def test_async_stderr_is_drained_and_bounded(async_cli):
    async_cli.raw(_line({"type": "stopping", "timestampMs": 1}), stderr="diagnostic ♥\n" * 30000)

    async def scenario():
        async with async_cli.client() as client, client.events() as stream:
            assert [record.type async for record in stream] == ["stopping"]
        assert "diagnostic" in stream.stderr
        assert len(stream.stderr.encode()) <= 65540

    async_cli.run_async(scenario())


@pytest.mark.parametrize(
    ("output", "exit_code", "error_type"),
    [
        (b'{"schemaVersion":1', 5, VoltTimeoutError),
        (b"not json\n", 0, ProtocolError),
        (b"\xff\n", 0, ProtocolError),
        (_line({"type": "refresh", "timestampMs": 1}).rstrip(b"\n"), 0, ProtocolError),
    ],
)
def test_async_stream_errors_preserve_metadata_and_cleanup(
    async_cli, output, exit_code, error_type
):
    async_cli.raw(output, exit_code=exit_code, stderr="fixture diagnostic")

    async def scenario():
        async with async_cli.client() as client, client.events() as stream:
            with pytest.raises(error_type) as caught:
                await anext(stream)
        assert "fixture diagnostic" in caught.value.stderr
        assert stream.closed

    async_cli.run_async(scenario())


def test_async_process_timeout_terminates_idle_subscription_without_consumption(async_cli):
    _live(async_cli, _log())

    async def scenario():
        async with async_cli.client(process_timeout=0.2) as client:
            async with client.events() as stream:
                await asyncio.sleep(0.3)
                with pytest.raises(VoltTimeoutError) as caught:
                    await anext(stream)
                assert caught.value.code == "PROCESS_TIMEOUT"

    async_cli.run_async(scenario())
