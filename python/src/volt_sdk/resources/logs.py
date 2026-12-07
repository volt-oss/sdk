"""Retained script messages and live output subscriptions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._async_stream import AsyncStream
from .._events import parse_logs
from .._protocol import validate_id
from .._stream import Stream
from ..types import LogEntry

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Logs:
    def __init__(self, client: Volt) -> None:
        self._client = client

    def _arguments(self, account: str | None, client: str | None, tail: int) -> list[str]:
        if (account is not None) + (client is not None) != 1:
            raise ValueError("Choose exactly one of account=... or client=...")
        if type(tail) is not int or not 0 <= tail <= 10000:
            raise ValueError("tail must be an integer from 0 to 10000")
        name, value = ("account", account) if account is not None else ("client", client)
        assert value is not None
        validate_id(value, name)
        return [f"--{name}={value}", f"--tail={tail}"]

    def list(
        self, *, account: str | None = None, client: str | None = None, tail: int = 100
    ) -> list[LogEntry]:
        """Read retained complete messages, including disconnected sessions."""
        return parse_logs(self._client._request("logs", *self._arguments(account, client, tail)))

    def follow(
        self, *, account: str | None = None, client: str | None = None, tail: int = 100
    ) -> Stream:
        """Follow messages and notifications. Use with/as when breaking early."""
        arguments = self._arguments(account, client, tail)
        return Stream(self._client._process.start_lines("logs", *arguments, "--follow"))


class AsyncLogs:
    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    def _arguments(self, account: str | None, client: str | None, tail: int) -> list[str]:
        if (account is not None) + (client is not None) != 1:
            raise ValueError("Choose exactly one of account=... or client=...")
        if type(tail) is not int or not 0 <= tail <= 10000:
            raise ValueError("tail must be an integer from 0 to 10000")
        name, value = ("account", account) if account is not None else ("client", client)
        assert value is not None
        validate_id(value, name)
        return [f"--{name}={value}", f"--tail={tail}"]

    async def list(
        self, *, account: str | None = None, client: str | None = None, tail: int = 100
    ) -> list[LogEntry]:
        """Read retained complete messages, including disconnected sessions."""
        return parse_logs(
            await self._client._request("logs", *self._arguments(account, client, tail))
        )

    def follow(
        self, *, account: str | None = None, client: str | None = None, tail: int = 100
    ) -> AsyncStream:
        """Return a lazy subscription; use async with when breaking early."""
        arguments = self._arguments(account, client, tail)
        self._client._process.check_open()
        return AsyncStream(self._client._process, ("logs", *arguments, "--follow"))
