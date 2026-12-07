"""Asyncio subprocess ownership, pipe reads, deadlines, and cancellation cleanup."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from ._process import _CREATION_FLAGS, CommandResult, _find_executable, _validate_options
from .errors import CliExecutionError, VoltError, VoltTimeoutError

T = TypeVar("T")


async def finish_cleanup(task: asyncio.Task[T]) -> T:
    """Finish owned cleanup even on repeated cancellation, then propagate cancellation."""
    cancelled: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if task.cancelled():
                raise
            cancelled = error
    result = task.result()
    if cancelled is not None:
        raise cancelled
    return result


class AsyncCliProcess:
    def __init__(
        self,
        *,
        executable: str | Path | None,
        timeout: float | None,
        process_timeout: float | None,
        cwd: str | Path | None,
    ) -> None:
        self._executable = executable
        self._resolved: str | None = None
        self._timeout, self._process_timeout, self._cwd = _validate_options(
            timeout, process_timeout, cwd
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self.closed = False
        self.closed_event = asyncio.Event()
        self._children: set[AsyncChild] = set()
        self._launches: set[asyncio.Task[AsyncChild]] = set()
        self._close_task: asyncio.Task[None] | None = None

    def check_open(self) -> None:
        if self.closed:
            raise VoltError("This Volt client is closed.", code="CLIENT_CLOSED")

    def ensure_open(self) -> None:
        self.check_open()
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise VoltError(
                "Use an AsyncVolt client within one event loop.", code="EVENT_LOOP_MISMATCH"
            )

    def _deadline(self, deadline: float | None) -> float | None:
        if self._process_timeout is None:
            return deadline
        own = time.monotonic() + self._process_timeout
        return min(own, deadline) if deadline is not None else own

    @staticmethod
    def _remaining(deadline: float | None) -> float | None:
        if deadline is None:
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise VoltTimeoutError("The subprocess deadline expired.", code="PROCESS_TIMEOUT")
        return remaining

    async def _spawn(
        self,
        arguments: tuple[str, ...],
        *,
        piped_input: bool = False,
        executable: str | Path | None = None,
    ) -> AsyncChild:
        self.ensure_open()
        if executable is not None:
            resolved = await asyncio.to_thread(_find_executable, executable)
        else:
            if self._resolved is None:
                self._resolved = await asyncio.to_thread(_find_executable, self._executable)
            resolved = self._resolved
        self.ensure_open()
        command = [resolved, "--json", "--no-input"]
        if self._timeout is not None:
            command.extend(["--timeout", f"{math.ceil(self._timeout * 1000)}ms"])
        command.extend(arguments)

        async def launch() -> AsyncChild:
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdin=asyncio.subprocess.PIPE if piped_input else asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self._cwd,
                    creationflags=_CREATION_FLAGS,
                )
            except NotImplementedError as error:
                raise CliExecutionError(
                    "The event loop must support subprocesses to run Volt (Proactor on Windows).",
                    code="CLI_START_FAILED",
                ) from error
            except OSError as error:
                raise CliExecutionError(
                    f"Could not start Volt: {error}", code="CLI_START_FAILED"
                ) from error
            child = AsyncChild(process, self._children.discard)
            self._children.add(child)
            return child

        task = asyncio.create_task(launch(), name="volt-async-spawn")
        self._launches.add(task)
        try:
            try:
                child = await asyncio.shield(task)
            except BaseException:

                async def reclaim() -> None:
                    try:
                        created = await task
                    except Exception:
                        return
                    await created.close()

                await finish_cleanup(
                    asyncio.create_task(reclaim(), name="volt-async-spawn-cleanup")
                )
                raise
            if self.closed:
                await child.close()
                self.check_open()
            return child
        finally:
            self._launches.discard(task)

    async def run(
        self,
        *arguments: str,
        input: bytes | None = None,
        executable: str | Path | None = None,
        deadline: float | None = None,
    ) -> CommandResult:
        end = self._deadline(deadline)
        child = await self._spawn(arguments, piped_input=input is not None, executable=executable)
        child.communication = asyncio.create_task(
            child.process.communicate(input), name=f"volt-async-communicate-{child.process.pid}"
        )
        try:
            try:
                stdout, stderr = await asyncio.wait_for(
                    asyncio.shield(child.communication), timeout=self._remaining(end)
                )
            except TimeoutError as error:
                await child.close()
                raise VoltTimeoutError(
                    "Volt exceeded the subprocess deadline. Submitted work may still finish; "
                    "check current state before retrying.",
                    code="PROCESS_TIMEOUT",
                    exit_code=child.process.returncode,
                    stderr=child.output()[1].decode("utf-8", errors="replace"),
                ) from error
            self.ensure_open()
            assert child.process.returncode is not None
            return CommandResult(stdout, stderr, child.process.returncode)
        finally:
            await child.close()

    async def start_lines(
        self,
        *arguments: str,
        executable: str | Path | None = None,
        deadline: float | None = None,
        stderr_events: bool = False,
    ) -> AsyncLineProcess:
        end = self._deadline(deadline)
        child = await self._spawn(arguments, executable=executable)
        try:
            pipe = AsyncLineProcess(child, end, stderr_events=stderr_events)
            child.pipe = pipe
            return pipe
        except BaseException:
            await child.close()
            raise

    async def run_progress(
        self, *arguments: str, on_stderr: Callable[[bytes], Awaitable[None]]
    ) -> CommandResult:
        pipe = await self.start_lines(*arguments, stderr_events=True)
        stdout = bytearray()
        try:
            while (event := await pipe.next_event()) is not None:
                channel, line = event
                if channel == "stdout":
                    stdout.extend(line)
                else:
                    await on_stderr(line)
            self.ensure_open()
            return await pipe.complete(bytes(stdout))
        except BaseException as error:
            await pipe.close()
            if isinstance(error, VoltError):
                error.stderr = pipe.stderr.decode("utf-8", errors="replace")
            raise
        finally:
            await pipe.close()

    async def _finish_close(self) -> None:
        if self._launches:
            await asyncio.gather(*tuple(self._launches), return_exceptions=True)
        await asyncio.gather(*(child.close() for child in tuple(self._children)))

    async def sleep_or_closed(self, delay: float) -> None:
        try:
            await asyncio.wait_for(self.closed_event.wait(), timeout=delay)
        except TimeoutError:
            pass

    async def close(self) -> None:
        if self._close_task is None:
            self.ensure_open()
            self.closed = True
            self.closed_event.set()
            self._close_task = asyncio.create_task(
                self._finish_close(), name="volt-async-client-close"
            )
        await finish_cleanup(self._close_task)


class AsyncChild:
    def __init__(
        self, process: asyncio.subprocess.Process, release: Callable[[AsyncChild], None]
    ) -> None:
        self.process = process
        self._release = release
        self.communication: asyncio.Task[tuple[bytes, bytes]] | None = None
        self.pipe: AsyncLineProcess | None = None
        self.closed = False
        self._close_task: asyncio.Task[None] | None = None

    def kill(self) -> None:
        if self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass

    def output(self) -> tuple[bytes, bytes]:
        task = self.communication
        if task is not None and task.done() and not task.cancelled() and task.exception() is None:
            return task.result()
        return b"", b""

    async def _finish_close(self) -> None:
        self.kill()
        if self.pipe is not None:
            await self.pipe.finish_close()
        else:
            if self.communication is None:
                self.communication = asyncio.create_task(
                    self.process.communicate(), name=f"volt-async-drain-{self.process.pid}"
                )
            await asyncio.gather(self.communication, return_exceptions=True)
        await self.process.wait()
        self._release(self)

    async def close(self) -> None:
        if self._close_task is None:
            self.closed = True
            if self.pipe is not None:
                self.pipe.stop_output.set()
            self._close_task = asyncio.create_task(
                self._finish_close(), name=f"volt-async-child-close-{self.process.pid}"
            )
        await finish_cleanup(self._close_task)


class AsyncLineProcess:
    def __init__(self, child: AsyncChild, deadline: float | None, *, stderr_events: bool) -> None:
        self.child = child
        self.stop_output = asyncio.Event()
        self._queue: asyncio.Queue[tuple[str, bytes | Exception | None]] = asyncio.Queue(maxsize=64)
        self._stderr = bytearray()
        self._stderr_events = stderr_events
        self._eof: set[str] = set()
        self._timed_out = False
        self._readers = [
            asyncio.create_task(
                self._read(channel), name=f"volt-async-{channel}-{child.process.pid}"
            )
            for channel in ("stdout", "stderr")
        ]
        self._watchdog = (
            asyncio.create_task(
                self._expire(deadline), name=f"volt-async-deadline-{child.process.pid}"
            )
            if deadline is not None
            else None
        )

    @property
    def closed(self) -> bool:
        return self.child.closed

    @property
    def stderr(self) -> bytes:
        return bytes(self._stderr)

    async def _expire(self, deadline: float) -> None:
        await asyncio.sleep(max(0, deadline - time.monotonic()))
        if not self.closed and self.child.process.returncode is None:
            self._timed_out = True
            self.stop_output.set()
            self.child.kill()

    async def _put(self, channel: str, value: bytes | Exception | None) -> None:
        if self.stop_output.is_set():
            return
        try:
            self._queue.put_nowait((channel, value))
            return
        except asyncio.QueueFull:
            pass
        put = asyncio.create_task(self._queue.put((channel, value)))
        stop = asyncio.create_task(self.stop_output.wait())
        try:
            await asyncio.wait((put, stop), return_when=asyncio.FIRST_COMPLETED)
        finally:
            put.cancel()
            stop.cancel()
            await asyncio.gather(put, stop, return_exceptions=True)

    async def _read(self, channel: str) -> None:
        reader = self.child.process.stdout if channel == "stdout" else self.child.process.stderr
        assert reader is not None
        buffer = bytearray()
        try:
            while chunk := await reader.read(65536):
                if channel == "stderr":
                    self._stderr.extend(chunk)
                    del self._stderr[:-65536]
                    if not self._stderr_events:
                        continue
                if self.stop_output.is_set():
                    buffer.clear()
                    continue
                buffer.extend(chunk)
                start = 0
                while (end := buffer.find(b"\n", start)) >= 0:
                    await self._put(channel, bytes(buffer[start : end + 1]))
                    start = end + 1
                if start:
                    del buffer[:start]
            if buffer:
                await self._put(channel, bytes(buffer))
            await self._put(channel, None)
        except (OSError, ValueError) as error:
            await self._put(channel, error)

    def _check_timeout(self) -> None:
        if self._timed_out:
            raise VoltTimeoutError(
                "Volt exceeded the subprocess deadline. Submitted work may still finish; "
                "check current state before retrying.",
                code="PROCESS_TIMEOUT",
                exit_code=self.child.process.returncode,
                stderr=self.stderr.decode("utf-8", errors="replace"),
            )

    async def next_event(self) -> tuple[str, bytes] | None:
        while not self.closed:
            self._check_timeout()
            if len(self._eof) == 2:
                return None
            try:
                channel, value = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                get = asyncio.create_task(self._queue.get())
                stop = asyncio.create_task(self.stop_output.wait())
                try:
                    await asyncio.wait((get, stop), return_when=asyncio.FIRST_COMPLETED)
                    self._check_timeout()
                    if self.closed:
                        return None
                    channel, value = get.result()
                finally:
                    get.cancel()
                    stop.cancel()
                    await asyncio.gather(get, stop, return_exceptions=True)
            if value is None:
                self._eof.add(channel)
            elif isinstance(value, Exception):
                raise CliExecutionError(
                    "Could not read Volt's output.",
                    code="CLI_IO_FAILED",
                    exit_code=self.child.process.returncode,
                    stderr=self.stderr.decode("utf-8", errors="replace"),
                ) from value
            else:
                return channel, value
        return None

    async def complete(self, stdout: bytes = b"") -> CommandResult:
        code = await self.child.process.wait()
        self._check_timeout()
        return CommandResult(stdout, self.stderr, code)

    async def finish_close(self) -> None:
        self.stop_output.set()
        if self._watchdog is not None:
            self._watchdog.cancel()
            await asyncio.gather(self._watchdog, return_exceptions=True)
            self._watchdog = None
        await asyncio.gather(*self._readers, return_exceptions=True)
        self._readers.clear()
        while not self._queue.empty():
            self._queue.get_nowait()

    async def close(self) -> None:
        await self.child.close()
