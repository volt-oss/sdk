"""Closable, synchronous iterators over complete CLI JSON lines."""

from __future__ import annotations

from collections.abc import Iterator
from types import TracebackType

from ._events import parse_event
from ._process import CommandResult, LineProcess
from ._protocol import _error_type, decode_result
from .errors import CliExecutionError, ProtocolError, VoltError
from .types import StreamEvent


class Stream(Iterator[StreamEvent]):
    """A single CLI subscription. Use with/as or close() when breaking early."""

    def __init__(self, pipe: LineProcess) -> None:
        self._pipe = pipe

    @property
    def closed(self) -> bool:
        return self._pipe.closed

    @property
    def stderr(self) -> str:
        """The most recent 64 KiB of diagnostic stderr."""
        return self._pipe.stderr.decode("utf-8", errors="replace")

    def __enter__(self) -> Stream:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def __iter__(self) -> Stream:
        return self

    def __next__(self) -> StreamEvent:
        if self.closed:
            raise StopIteration
        try:
            while (event := self._pipe.next_event()) is not None:
                channel, line = event
                if channel != "stdout":
                    continue
                if not line.endswith(b"\n"):
                    while self._pipe.next_event() is not None:
                        pass
                    result = self._pipe.complete()
                    if result.exit_code:
                        self._raise_exit(result.exit_code)
                    raise ProtocolError(
                        "Volt ended with an incomplete JSON stream record.",
                        code="INVALID_RESPONSE",
                        exit_code=result.exit_code,
                        stderr=self.stderr,
                    )
                data = decode_result(CommandResult(line, self._pipe.stderr, 0), streaming=True)
                return parse_event(data)
            if not self.closed:
                result = self._pipe.complete()
                if result.exit_code:
                    self._raise_exit(result.exit_code)
        except BaseException as error:
            observed_exit = self._pipe.child.poll()
            self.close()
            if isinstance(error, VoltError):
                error.stderr = self.stderr
                if error.exit_code is None:
                    error.exit_code = observed_exit
            raise
        self.close()
        raise StopIteration

    def _raise_exit(self, code: int) -> None:
        error_codes = {
            3: "LOGIN_REQUIRED",
            4: "TARGET_UNAVAILABLE",
            5: "TIMEOUT",
            6: "PARTIAL_FAILURE",
            130: "CANCELLED",
        }
        error_code = error_codes.get(code, "CLI_EXITED")
        error_type = _error_type(error_code, code) if code in error_codes else CliExecutionError
        raise error_type(
            f"Volt's stream exited with code {code} without a final error record.",
            code=error_code,
            exit_code=code,
            stderr=self.stderr,
        )

    def close(self) -> None:
        """Release this CLI subscription, leaving the shared service and games running."""
        self._pipe.close()
