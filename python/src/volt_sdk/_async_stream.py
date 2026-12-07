"""Lazy, context-managed async iterators over the same public stream records."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import TracebackType

from ._async_process import AsyncCliProcess, AsyncLineProcess, finish_cleanup
from ._events import parse_event
from ._process import CommandResult
from ._protocol import _error_type, decode_result
from .errors import CliExecutionError, ProtocolError, VoltError
from .types import StreamEvent


class AsyncStream(AsyncIterator[StreamEvent]):
    """A lazy subscription supporting async with, async for, and await close()."""

    def __init__(self, owner: AsyncCliProcess, arguments: tuple[str, ...]) -> None:
        self._owner = owner
        self._arguments = arguments
        self._pipe: AsyncLineProcess | None = None
        self._start_lock = asyncio.Lock()
        self._closed = False
        self._reading = False
        self._close_task: asyncio.Task[None] | None = None

    @property
    def closed(self) -> bool:
        return self._closed or self._owner.closed or self._pipe is not None and self._pipe.closed

    @property
    def stderr(self) -> str:
        """The latest 64 KiB of diagnostic stderr, or empty before startup."""
        return self._pipe.stderr.decode("utf-8", errors="replace") if self._pipe is not None else ""

    async def _start(self) -> AsyncLineProcess:
        async with self._start_lock:
            if self.closed:
                raise VoltError("This stream is closed.", code="STREAM_CLOSED")
            if self._pipe is None:
                self._pipe = await self._owner.start_lines(*self._arguments)
            if self.closed:
                await self._pipe.close()
                raise VoltError("This stream is closed.", code="STREAM_CLOSED")
            return self._pipe

    async def __aenter__(self) -> AsyncStream:
        try:
            await self._start()
            return self
        except BaseException:
            await self.close()
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    def __aiter__(self) -> AsyncStream:
        return self

    async def __anext__(self) -> StreamEvent:
        if self.closed:
            raise StopAsyncIteration
        if self._reading:
            raise VoltError("Use one consumer per async stream.", code="STREAM_IN_USE")
        self._reading = True
        try:
            pipe = await self._start()
            while (event := await pipe.next_event()) is not None:
                channel, line = event
                if channel != "stdout":
                    continue
                if not line.endswith(b"\n"):
                    while await pipe.next_event() is not None:
                        pass
                    result = await pipe.complete()
                    if result.exit_code:
                        self._raise_exit(result.exit_code)
                    raise ProtocolError(
                        "Volt ended with an incomplete JSON stream record.",
                        code="INVALID_RESPONSE",
                        exit_code=result.exit_code,
                        stderr=self.stderr,
                    )
                return parse_event(
                    decode_result(CommandResult(line, pipe.stderr, 0), streaming=True)
                )
            if not self.closed:
                result = await pipe.complete()
                if result.exit_code:
                    self._raise_exit(result.exit_code)
        except BaseException as error:
            observed = self._pipe.child.process.returncode if self._pipe is not None else None
            await self.close()
            if isinstance(error, VoltError):
                if error.code == "STREAM_CLOSED":
                    raise StopAsyncIteration from None
                error.stderr = self.stderr
                if error.exit_code is None:
                    error.exit_code = observed
            raise
        finally:
            self._reading = False
        await self.close()
        raise StopAsyncIteration

    def _raise_exit(self, code: int) -> None:
        codes = {
            3: "LOGIN_REQUIRED",
            4: "TARGET_UNAVAILABLE",
            5: "TIMEOUT",
            6: "PARTIAL_FAILURE",
            130: "CANCELLED",
        }
        name = codes.get(code, "CLI_EXITED")
        error_type = _error_type(name, code) if code in codes else CliExecutionError
        raise error_type(
            f"Volt's stream exited with code {code} without a final error record.",
            code=name,
            exit_code=code,
            stderr=self.stderr,
        )

    async def _finish_close(self) -> None:
        async with self._start_lock:
            if self._pipe is not None:
                await self._pipe.close()

    async def close(self) -> None:
        """Close this subscription without stopping the shared service or games."""
        if self._close_task is None:
            self._closed = True
            self._close_task = asyncio.create_task(
                self._finish_close(), name="volt-async-stream-close"
            )
        await finish_cleanup(self._close_task)
