import json
import threading
import time

import pytest

from volt_sdk import (
    Event,
    LogEntry,
    ProtocolError,
    SnapshotEvent,
    Stream,
    UnknownEvent,
    VoltCancelledError,
    VoltTimeoutError,
)


def _line(data):
    return (
        json.dumps(
            {"schemaVersion": 1, "ok": True, "data": data, "error": None}, ensure_ascii=False
        )
        + "\n"
    ).encode("utf-8")


def _log(**extra):
    return {
        "type": "log",
        "timestampMs": 123,
        "clientId": "client-1",
        "accountId": None,
        "severity": "warning",
        "content": "first line\n♥ second line",
        **extra,
    }


def _live(fake_cli, data):
    fake_cli.raw(b"", steps=[("stdout", _line(data), 0), ("stdout", b"", 30)])


def test_retained_logs_preserve_complete_unicode_messages_and_truncation(fake_cli):
    data = {"entries": [_log(truncated=True)]}
    fake_cli.reply({"schemaVersion": 1, "ok": True, "data": data, "error": None})
    with fake_cli.client() as volt:
        entry = volt.logs.list(account="--saved", tail=0)[0]
    assert isinstance(entry, LogEntry)
    assert entry.content == "first line\n♥ second line"
    assert entry.truncated is True
    assert entry.account_id is None
    assert fake_cli.record()["arguments"][2:] == ["logs", "--account=--saved", "--tail=0"]


def test_follow_yields_before_child_exits_and_context_closes_it(fake_cli):
    _live(fake_cli, _log())
    with fake_cli.client() as volt:
        with volt.logs.follow(client="--client", tail=0) as stream:
            assert isinstance(stream, Stream)
            assert next(stream).content == "first line\n♥ second line"
            assert fake_cli.children[0].poll() is None
        assert stream.closed is True
    assert fake_cli.children[0].poll() is not None
    assert fake_cli.record()["arguments"][2:] == [
        "logs",
        "--client=--client",
        "--tail=0",
        "--follow",
    ]


def test_stream_reads_fragmented_utf8_and_multiple_lines(fake_cli):
    record = _line(_log())
    steps = [("stdout", record[index : index + 1], 0) for index in range(len(record))]
    steps.append(("stdout", _line({"type": "stopping", "timestampMs": 456}), 0))
    fake_cli.raw(b"", steps=steps)
    with fake_cli.client() as volt, volt.events() as stream:
        values = list(stream)
    assert values[0].content == "first line\n♥ second line"
    assert values[1].type == "stopping"
    assert stream.closed is True


def test_snapshot_refresh_and_unknown_notifications_are_typed(fake_cli):
    snapshot = {
        "type": "snapshot",
        "timestampMs": 1,
        "accounts": fake_cli.load("accounts")["data"]["accounts"],
        "clients": fake_cli.load("clients")["data"]["clients"],
        "settings": {},
        "configuration": {"secretsRedacted": True},
        "auth": fake_cli.load("auth")["data"],
    }
    future = {"type": "future_notice", "timestampMs": 4, "new": {"keep": True}}
    fake_cli.raw(
        b"".join(
            _line(value)
            for value in [snapshot, {"type": "refresh", "timestampMs": 2}, snapshot, future]
        )
    )
    with fake_cli.client() as volt, volt.events() as stream:
        values = list(stream)
    assert isinstance(values[0], SnapshotEvent)
    assert values[0].accounts[0].user_id == "18446744073709551614"
    assert values[0].auth.status == "signed_in"
    assert isinstance(values[1], Event)
    assert values[1].type == "refresh"
    assert isinstance(values[2], SnapshotEvent)
    assert isinstance(values[3], UnknownEvent)
    assert values[3].data == future


@pytest.mark.parametrize(
    "kind",
    [
        "logs_truncated",
        "logs_cleared",
        "refresh",
        "stopping",
        "clients_changed",
        "accounts_changed",
        "settings_changed",
        "updates_changed",
    ],
)
def test_change_notifications_are_not_silently_discarded(fake_cli, kind):
    fake_cli.raw(_line({"type": kind, "timestampMs": 1, "clientId": "c", "accountId": None}))
    with fake_cli.client() as volt, volt.logs.follow(account="saved") as stream:
        event = next(stream)
        assert isinstance(event, Event)
        assert event.type == kind


def test_auth_and_installation_events_have_public_typed_payloads(fake_cli):
    fake_cli.raw(
        _line({"type": "auth_changed", "timestampMs": 1, "auth": fake_cli.load("auth")["data"]})
        + _line(
            {
                "type": "installation_changed",
                "timestampMs": 2,
                "id": "job",
                "phase": "running",
                "progress": {"percent": 50},
            }
        )
    )
    with fake_cli.client() as volt, volt.events() as stream:
        assert next(stream).auth.status == "signed_in"
        assert next(stream).progress.percent == 50


def test_unknown_event_payload_is_preserved_even_with_unfamiliar_metadata(fake_cli):
    data = {"type": "future_notice", "timestampMs": "a future representation", "payload": [1, 2]}
    fake_cli.raw(_line(data))
    with fake_cli.client() as volt, volt.events() as stream:
        event = next(stream)
    assert isinstance(event, UnknownEvent)
    assert event.timestamp_ms is None
    assert event.data == data


def test_request_timeout_does_not_limit_a_healthy_stream(fake_cli):
    fake_cli.raw(b"", steps=[("stdout", _line({"type": "refresh", "timestampMs": 1}), 0.1)])
    with fake_cli.client(timeout=0.001) as volt, volt.events() as stream:
        assert next(stream).type == "refresh"


def test_stderr_is_drained_and_bounded_without_polluting_events(fake_cli):
    fake_cli.raw(_line({"type": "stopping", "timestampMs": 1}), stderr="diagnostic ♥\n" * 30000)
    with fake_cli.client() as volt, volt.events() as stream:
        assert [value.type for value in stream] == ["stopping"]
    assert len(stream.stderr.encode("utf-8")) <= 65540  # A split UTF-8 character may be replaced.
    assert "diagnostic" in stream.stderr


@pytest.mark.parametrize(
    ("output", "code", "error_type"),
    [
        (b'{"schemaVersion":1', 130, VoltCancelledError),
        (b'{"schemaVersion":1', 5, VoltTimeoutError),
        (_line({"type": "refresh", "timestampMs": 1}).rstrip(b"\n"), 0, ProtocolError),
        (b"not json\n", 0, ProtocolError),
        (b"\xff\n", 0, ProtocolError),
    ],
)
def test_broken_stream_records_preserve_exit_code_and_cleanup(fake_cli, output, code, error_type):
    fake_cli.raw(output, exit_code=code, stderr="fixture diagnostic")
    with fake_cli.client() as volt, volt.events() as stream:
        with pytest.raises(error_type) as caught:
            list(stream)
    assert stream.closed is True
    assert "fixture diagnostic" in caught.value.stderr
    assert fake_cli.children[0].poll() is not None


def test_final_stream_error_preserves_code_and_known_data(fake_cli):
    data = {"type": "error", "timestampMs": 1, "status": "offline"}
    record = {
        "schemaVersion": 1,
        "ok": False,
        "data": data,
        "error": {"code": "TIMEOUT", "message": "Could not reconnect"},
    }
    fake_cli.raw(
        _line({"type": "refresh", "timestampMs": 0}) + (json.dumps(record) + "\n").encode(),
        exit_code=5,
    )
    with fake_cli.client() as volt, volt.events() as stream:
        assert next(stream).type == "refresh"
        with pytest.raises(VoltTimeoutError) as caught:
            next(stream)
    assert caught.value.code == "TIMEOUT"
    assert caught.value.data == data


def test_nonzero_exit_without_final_error_is_not_silent(fake_cli):
    fake_cli.raw(_line({"type": "refresh", "timestampMs": 1}), exit_code=5)
    with fake_cli.client() as volt, volt.events() as stream:
        assert next(stream).type == "refresh"
        with pytest.raises(VoltTimeoutError) as caught:
            next(stream)
    assert caught.value.exit_code == 5


def test_closing_client_releases_multiple_subscriptions_and_blocked_reader(fake_cli):
    _live(fake_cli, {"type": "refresh", "timestampMs": 1})
    volt = fake_cli.client()
    first, second = volt.events(), volt.events()
    assert next(first).type == "refresh"
    assert next(second).type == "refresh"
    stopped = threading.Event()

    def consume():
        assert list(first) == []
        stopped.set()

    worker = threading.Thread(target=consume, daemon=True)
    worker.start()
    volt.close()
    assert stopped.wait(timeout=2)
    worker.join(timeout=2)
    assert first.closed and second.closed
    assert all(child.poll() is not None for child in fake_cli.children)


def test_slow_consumer_can_close_a_full_queue_without_leaking_threads(fake_cli):
    fake_cli.raw(_line(_log()) * 5000)
    with fake_cli.client() as volt:
        stream = volt.events()
        next(stream)
        stream.close()
        stream.close()
    assert fake_cli.children[0].poll() is not None
    assert not any(
        thread.name.startswith("volt-") and thread.is_alive() for thread in threading.enumerate()
    )


def test_explicit_process_deadline_kills_idle_stream_even_without_consumption(fake_cli):
    _live(fake_cli, _log())
    with fake_cli.client(process_timeout=0.2) as volt, volt.events() as stream:
        time.sleep(0.3)
        with pytest.raises(VoltTimeoutError) as caught:
            next(stream)
    assert caught.value.code == "PROCESS_TIMEOUT"
    assert fake_cli.children[0].poll() is not None


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"account": "a", "client": "c"},
        {"client": ""},
        {"client": "c", "tail": -1},
        {"client": "c", "tail": True},
        {"client": "c", "tail": 10001},
    ],
)
def test_bad_log_selections_fail_before_spawning(fake_cli, options):
    with fake_cli.client() as volt, pytest.raises((ValueError, TypeError)):
        volt.logs.follow(**options)
    assert fake_cli.commands == []
