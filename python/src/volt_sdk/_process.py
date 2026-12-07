"""Executable discovery, concurrent pipe reads, and owned CLI process cleanup."""

from __future__ import annotations

import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen

from .errors import CliExecutionError, CliNotFoundError, VoltError, VoltTimeoutError

if sys.platform == "win32":
    _CREATION_FLAGS = subprocess.CREATE_NO_WINDOW
else:
    _CREATION_FLAGS = 0


@dataclass(frozen=True, slots=True)
class CommandResult:
    stdout: bytes
    stderr: bytes
    exit_code: int


def _validate_timeout(value: float | None, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number of seconds or None")
    try:
        seconds = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be a positive, finite number of seconds") from error
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be a positive, finite number of seconds")
    return seconds


def _find_executable(executable: str | Path | None) -> str:
    if isinstance(executable, Path):
        candidate = os.fspath(executable.expanduser().resolve())
    else:
        candidate = os.path.expanduser(executable) if executable is not None else "volt"
    if not candidate or "\0" in candidate:
        raise ValueError("executable must be a nonempty path or command name without null bytes")
    found = shutil.which(candidate)
    if found is None:
        raise CliNotFoundError(
            "Volt CLI was not found. Install the Volt desktop package, open a new terminal, "
            "or pass Volt(executable=...) with the path to the CLI.",
            code="CLI_NOT_FOUND",
        )
    resolved = Path(found).resolve()
    if os.name == "nt" and resolved.suffix.lower() in {".bat", ".cmd"}:
        raise CliExecutionError(
            "Use the Volt executable directly rather than a batch script.",
            code="INVALID_EXECUTABLE",
        )
    return os.fspath(resolved)


def _validate_options(
    timeout: float | None,
    process_timeout: float | None,
    cwd: str | Path | None,
) -> tuple[float | None, float | None, Path | None]:
    request_timeout = _validate_timeout(timeout, "timeout")
    if request_timeout is not None and request_timeout > 86_400:
        raise ValueError("timeout must not exceed 24 hours")
    overall_timeout = _validate_timeout(process_timeout, "process_timeout")
    directory = Path(cwd).expanduser().resolve() if cwd is not None else None
    if directory is not None and not directory.is_dir():
        raise ValueError("cwd must be an existing directory")
    return request_timeout, overall_timeout, directory


class CliProcess:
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
        self._lock = threading.Lock()
        self._closed = False
        self._children: set[Popen[bytes]] = set()
        self._pipes: set[LineProcess] = set()

    def ensure_open(self) -> None:
        with self._lock:
            if self._closed:
                raise VoltError("This Volt client is closed.", code="CLIENT_CLOSED")

    def _spawn(
        self,
        arguments: tuple[str, ...],
        *,
        piped_input: bool = False,
        executable: str | Path | None = None,
    ) -> Popen[bytes]:
        # The caller holds _lock until the child is registered.
        if self._closed:
            raise VoltError("This Volt client is closed.", code="CLIENT_CLOSED")
        if executable is None:
            if self._resolved is None:
                self._resolved = _find_executable(self._executable)
            resolved = self._resolved
        else:
            resolved = _find_executable(executable)
        command = [resolved, "--json", "--no-input"]
        if self._timeout is not None:
            command.extend(["--timeout", f"{math.ceil(self._timeout * 1000)}ms"])
        command.extend(arguments)
        try:
            child = Popen(
                command,
                stdin=PIPE if piped_input else DEVNULL,
                stdout=PIPE,
                stderr=PIPE,
                cwd=self._cwd,
                shell=False,
                creationflags=_CREATION_FLAGS,
            )
        except OSError as error:
            raise CliExecutionError(
                f"Could not start Volt: {error}", code="CLI_START_FAILED"
            ) from error
        self._children.add(child)
        return child

    def _remaining(self, deadline: float | None) -> float | None:
        if deadline is None:
            return self._process_timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise VoltTimeoutError("The subprocess deadline expired.", code="PROCESS_TIMEOUT")
        return (
            min(remaining, self._process_timeout)
            if self._process_timeout is not None
            else remaining
        )

    def run(
        self,
        *arguments: str,
        input: bytes | None = None,
        executable: str | Path | None = None,
        deadline: float | None = None,
    ) -> CommandResult:
        timeout = self._remaining(deadline)
        with self._lock:
            child = self._spawn(arguments, piped_input=input is not None, executable=executable)
        try:
            with child:
                try:
                    stdout, stderr = child.communicate(input=input, timeout=timeout)
                except subprocess.TimeoutExpired as error:
                    child.kill()
                    stdout, stderr = child.communicate()
                    raise VoltTimeoutError(
                        "Volt exceeded the subprocess deadline. Submitted work may still finish; "
                        "check current state before retrying.",
                        code="PROCESS_TIMEOUT",
                        exit_code=child.returncode,
                        stderr=stderr.decode("utf-8", errors="replace"),
                    ) from error
                except BaseException:
                    if child.poll() is None:
                        child.kill()
                    child.communicate()
                    raise
                self.ensure_open()
                return CommandResult(stdout, stderr, child.returncode)
        finally:
            with self._lock:
                self._children.discard(child)

    def start_lines(
        self,
        *arguments: str,
        executable: str | Path | None = None,
        deadline: float | None = None,
    ) -> LineProcess:
        timeout = self._remaining(deadline)
        with self._lock:
            child = self._spawn(arguments, executable=executable)
            pipe = LineProcess(child, timeout, self._release_pipe)
            self._pipes.add(pipe)
            return pipe

    def _release_pipe(self, pipe: LineProcess) -> None:
        with self._lock:
            self._pipes.discard(pipe)
            self._children.discard(pipe.child)

    def run_progress(
        self,
        *arguments: str,
        on_stderr: Callable[[bytes], None],
        executable: str | Path | None = None,
    ) -> CommandResult:
        pipe = self.start_lines(*arguments, executable=executable)
        stdout = bytearray()
        try:
            while (event := pipe.next_event()) is not None:
                channel, line = event
                if channel == "stdout":
                    stdout.extend(line)
                else:
                    on_stderr(line)
            self.ensure_open()
            return pipe.complete(bytes(stdout))
        except BaseException as error:
            pipe.close()
            if isinstance(error, VoltError):
                error.stderr = pipe.stderr.decode("utf-8", errors="replace")
            raise
        finally:
            pipe.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            children = tuple(self._children)
            pipes = tuple(self._pipes)
        for pipe in pipes:
            pipe.close()
        for child in children:
            if child.poll() is None:
                child.kill()
        for child in children:
            child.wait()


class LineProcess:
    """Read both pipes concurrently with bounded buffering and explicit ownership."""

    def __init__(
        self,
        child: Popen[bytes],
        timeout: float | None,
        release: Callable[[LineProcess], None],
    ) -> None:
        self.child = child
        self._release = release
        self._queue: queue.Queue[tuple[str, bytes | Exception | None]] = queue.Queue(maxsize=64)
        self._stopped = threading.Event()
        self._timed_out = threading.Event()
        self._close_lock = threading.Lock()
        self._stderr_lock = threading.Lock()
        self._stderr = bytearray()
        self._eof: set[str] = set()
        self._readers = [
            threading.Thread(
                target=self._read, args=(channel,), daemon=True, name=f"volt-{channel}-{child.pid}"
            )
            for channel in ("stdout", "stderr")
        ]
        self._timer = threading.Timer(timeout, self._expire) if timeout is not None else None
        for reader in self._readers:
            reader.start()
        if self._timer is not None:
            self._timer.name = f"volt-deadline-{child.pid}"
            self._timer.daemon = True
            self._timer.start()

    @property
    def closed(self) -> bool:
        return self._stopped.is_set()

    @property
    def stderr(self) -> bytes:
        with self._stderr_lock:
            return bytes(self._stderr)

    def _expire(self) -> None:
        if not self.closed and self.child.poll() is None:
            self._timed_out.set()
            self.child.kill()

    def _put(self, channel: str, value: bytes | Exception | None) -> None:
        while not self.closed and not self._timed_out.is_set():
            try:
                self._queue.put((channel, value), timeout=0.05)
                return
            except queue.Full:
                pass

    def _read(self, channel: str) -> None:
        reader = self.child.stdout if channel == "stdout" else self.child.stderr
        assert reader is not None
        try:
            while True:
                line = reader.readline()
                if not line:
                    self._put(channel, None)
                    return
                if channel == "stderr":
                    with self._stderr_lock:
                        self._stderr.extend(line)
                        del self._stderr[:-65536]
                self._put(channel, line)
        except (OSError, ValueError) as error:
            if not self.closed:
                self._put(channel, error)

    def _check_timeout(self) -> None:
        if self._timed_out.is_set():
            raise VoltTimeoutError(
                "Volt exceeded the subprocess deadline. Submitted work may still finish; "
                "check current state before retrying.",
                code="PROCESS_TIMEOUT",
                exit_code=self.child.poll(),
                stderr=self.stderr.decode("utf-8", errors="replace"),
            )

    def next_event(self) -> tuple[str, bytes] | None:
        while not self.closed:
            self._check_timeout()
            if len(self._eof) == 2:
                return None
            try:
                channel, value = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if value is None:
                self._eof.add(channel)
            elif isinstance(value, Exception):
                raise CliExecutionError(
                    "Could not read Volt's output.",
                    code="CLI_IO_FAILED",
                    exit_code=self.child.poll(),
                    stderr=self.stderr.decode("utf-8", errors="replace"),
                ) from value
            else:
                return channel, value
        return None

    def complete(self, stdout: bytes = b"") -> CommandResult:
        code = self.child.wait()
        self._check_timeout()
        return CommandResult(stdout, self.stderr, code)

    def close(self) -> None:
        with self._close_lock:
            if self.closed:
                return
            self._stopped.set()
            if self._timer is not None:
                self._timer.cancel()
                self._timer.join()
                self._timer = None
            if self.child.poll() is None:
                self.child.kill()
            self.child.wait()
            for reader in self._readers:
                reader.join()
            self._readers.clear()
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            for handle in (self.child.stdout, self.child.stderr):
                if handle is not None:
                    handle.close()
            self._release(self)
