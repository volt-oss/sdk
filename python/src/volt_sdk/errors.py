"""Structured CLI failures and local SDK errors."""

from __future__ import annotations

from .types import (
    AccountImportResult,
    AuthState,
    BatchResult,
    JsonValue,
    Operation,
    TargetResult,
    UpdateBatchResult,
)


class VoltError(Exception):
    """Base error preserving the public CLI code, data, exit code, and stderr.

    Local SDK failures have an SDK-defined code and may have no exit code.
    Diagnostic stderr is available for inspection but is not added to str(error).
    """

    def __init__(
        self,
        message: str,
        *,
        code: str,
        exit_code: int | None = None,
        data: JsonValue = None,
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.exit_code = exit_code
        self.data = data
        self.stderr = stderr
        self.result: (
            AuthState | BatchResult | AccountImportResult | Operation | UpdateBatchResult | None
        ) = None


class CliNotFoundError(VoltError):
    """The requested Volt executable could not be found."""


class CliExecutionError(VoltError):
    """Volt could not start, or exited without a structured result."""


class ProtocolError(VoltError):
    """A CLI response is malformed, incompatible, or inconsistent."""


class AuthenticationError(VoltError):
    """Login is required, credentials were rejected, or a session expired."""


class TargetError(VoltError):
    """An account or client is missing, disconnected, or unselected."""


class VoltTimeoutError(VoltError):
    """A CLI request or the optional subprocess deadline timed out.

    An action may already have happened. Inspect current state before retrying.
    """


class PartialFailureError(VoltError):
    """Some targets failed; data preserves every target's result."""

    @property
    def results(self) -> list[TargetResult]:
        """Typed target results, or an empty list for a cookie import failure."""
        return self.result.results if isinstance(self.result, BatchResult) else []


class VoltCancelledError(VoltError):
    """The CLI reported cancellation; submitted work may still finish."""
