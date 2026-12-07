"""Public log records and notification decoding."""

from __future__ import annotations

from ._maintenance_protocol import parse_progress_value
from ._protocol import _Object, parse_account, parse_auth, parse_client
from .types import Event, JsonObject, JsonValue, LogEntry, SnapshotEvent, StreamEvent, UnknownEvent


def parse_log(value: JsonValue, path: str = "data") -> LogEntry:
    entry = _Object(value, path)
    kind = entry.text("type")
    if kind != "log":
        entry._invalid("type", "'log'")
    return LogEntry(
        type=kind,
        timestamp_ms=entry.count("timestampMs"),
        client_id=entry.text("clientId"),
        account_id=entry.string("accountId", nullable=True),
        severity=entry.text("severity"),
        content=entry.text("content"),
        truncated=entry.boolean("truncated") if "truncated" in entry.data else False,
    )


def parse_logs(data: JsonObject) -> list[LogEntry]:
    return [
        parse_log(value, f"data.entries[{index}]")
        for index, value in enumerate(_Object(data, "data").array("entries"))
    ]


def parse_event(data: JsonObject) -> StreamEvent:
    event = _Object(data, "data")
    kind = event.text("type")
    if kind == "log":
        return parse_log(data)
    if kind == "snapshot":
        return SnapshotEvent(
            type=kind,
            timestamp_ms=event.count("timestampMs"),
            accounts=[
                parse_account(value, f"data.accounts[{index}]")
                for index, value in enumerate(event.array("accounts"))
            ],
            clients=[
                parse_client(value, f"data.clients[{index}]")
                for index, value in enumerate(event.array("clients"))
            ],
            settings=event.object("settings").data,
            configuration=event.object("configuration").data,
            auth=parse_auth(event.object("auth").data, "data.auth"),
        )
    known = {
        "clients_changed",
        "accounts_changed",
        "settings_changed",
        "auth_changed",
        "logs_changed",
        "logs_cleared",
        "logs_truncated",
        "installation_changed",
        "updates_changed",
        "refresh",
        "stopping",
    }
    if kind not in known:
        timestamp = data.get("timestampMs")
        return UnknownEvent(
            type=kind,
            data=data,
            timestamp_ms=timestamp if type(timestamp) is int else None,
        )
    return Event(
        type=kind,
        timestamp_ms=event.count("timestampMs"),
        client_id=event.string("clientId", nullable=True) if "clientId" in data else None,
        account_id=event.string("accountId", nullable=True) if "accountId" in data else None,
        auth=parse_auth(event.object("auth").data, "data.auth") if kind == "auth_changed" else None,
        id=event.text("id") if kind == "installation_changed" else None,
        phase=event.text("phase") if kind == "installation_changed" else None,
        progress=parse_progress_value(event.value("progress"), "data.progress")
        if kind == "installation_changed"
        else None,
    )
