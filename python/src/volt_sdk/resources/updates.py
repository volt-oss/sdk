"""Checks, installation requests, and recorded operation control."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Literal, overload

from .._maintenance_protocol import parse_check, parse_operation, parse_update_batch
from .._process import _validate_timeout
from .._protocol import read_object, validate_id
from ..errors import CliNotFoundError, VoltError, VoltTimeoutError
from ..types import (
    AsyncProgressCallback,
    JsonObject,
    Operation,
    ProgressEvent,
    UpdateBatchResult,
    UpdateCheck,
)

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class _UpdateState:
    def __init__(self) -> None:
        self._known: OrderedDict[str, Operation] = OrderedDict()
        self._known_lock = threading.Lock()

    def _target(self, target: str) -> list[str]:
        if target not in ("app", "files", "roblox", "all"):
            raise ValueError("target must be 'app', 'files', 'roblox', or 'all'")
        return [] if target == "app" else [target]

    def _remember(self, operation: Operation) -> None:
        with self._known_lock:
            self._known[operation.id] = operation
            self._known.move_to_end(operation.id)
            while len(self._known) > 64:
                self._known.popitem(last=False)

    def _remember_data(self, data: JsonObject) -> None:
        if "operation" in data:
            self._remember(parse_operation(data["operation"]))
        elif "results" in data:
            for result in parse_update_batch(data).results:
                if result.operation is not None:
                    self._remember(result.operation)

    def _identity(self, operation: Operation | str) -> tuple[str, Operation | None]:
        if isinstance(operation, Operation):
            validate_id(operation.id, "operation.id")
            self._remember(operation)
            return (operation.id, operation)
        validate_id(operation, "operation")
        with self._known_lock:
            return (operation, self._known.get(operation))

    def _wait_timeout(self, id: str, current: Operation | None) -> None:
        error = VoltTimeoutError(
            "Timed out waiting for the operation. It was not cancelled.",
            code="TIMEOUT",
            data={"operationId": id},
        )
        error.result = current
        raise error


class Updates(_UpdateState):
    def __init__(self, client: Volt) -> None:
        super().__init__()
        self._client = client

    @overload
    def check(self, target: Literal["all"]) -> UpdateBatchResult: ...

    @overload
    def check(self, target: Literal["app", "files", "roblox"] = "app") -> UpdateCheck: ...

    @overload
    def check(self, target: str) -> UpdateCheck | UpdateBatchResult: ...

    def check(self, target: str = "app") -> UpdateCheck | UpdateBatchResult:
        """Check without installing; app checks do not start a service."""
        data = self._client._request("update", *self._target(target), "--check")
        return (
            parse_update_batch(data) if target == "all" else parse_check(read_object(data, "check"))
        )

    @overload
    def apply(
        self, target: Literal["all"], *, on_progress: Callable[[ProgressEvent], None] | None = None
    ) -> UpdateBatchResult: ...

    @overload
    def apply(
        self,
        target: Literal["files", "roblox"],
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
    ) -> Operation: ...

    @overload
    def apply(
        self,
        target: Literal["app"] = "app",
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
    ) -> Operation | UpdateCheck: ...

    @overload
    def apply(
        self, target: str, *, on_progress: Callable[[ProgressEvent], None] | None = None
    ) -> Operation | UpdateCheck | UpdateBatchResult: ...

    def apply(
        self, target: str = "app", *, on_progress: Callable[[ProgressEvent], None] | None = None
    ) -> Operation | UpdateCheck | UpdateBatchResult:
        """Apply an update. App returns after handoff, or a check when already current.

        App updates close this installation's desktop and stop its service.
        All delegates Roblox/files/app ordering and dependent skips to the CLI.
        """
        data = self._client._maintenance("update", *self._target(target), on_progress=on_progress)
        if target == "all":
            return parse_update_batch(data)
        if "check" in data:
            return parse_check(data["check"])
        return parse_operation(read_object(data, "operation"))

    def _control(
        self, action: str, operation: Operation | str, *, deadline: float | None = None
    ) -> Operation:
        id, previous = self._identity(operation)
        helper: Path | None = None
        if (
            previous is not None
            and previous.target == "app"
            and (
                not previous.finished
                or previous.phase in {"failed", "interrupted"}
                or action == "rollback"
            )
        ):
            helper = previous.status_executable
            if helper is not None and (not helper.is_absolute()):
                raise ValueError("status_executable must be an absolute executable path")
        try:
            try:
                data = self._client._request(
                    "update", action, "--", id, executable=helper, deadline=deadline
                )
            except CliNotFoundError:
                if helper is None or action != "status":
                    raise
                data = self._client._request("update", action, "--", id, deadline=deadline)
        except VoltError as error:
            if isinstance(error.result, Operation):
                self._remember(error.result)
            raise
        result = parse_operation(read_object(data, "operation"))
        self._remember(result)
        return result

    def status(self, operation: Operation | str) -> Operation:
        """Read recorded state, using a saved helper while the CLI is replaced."""
        return self._control("status", operation)

    def cancel(self, operation: Operation | str) -> Operation:
        """Request safe cleanup; an app installer already handed off cannot be cancelled."""
        return self._control("cancel", operation)

    def rollback(self, operation: Operation | str) -> Operation:
        """Explicitly retry a pending Windows package rollback using its saved helper."""
        _, previous = self._identity(operation)
        return self._control(
            "rollback", previous if previous is not None else self.status(operation)
        )

    def wait(
        self, operation: Operation | str, *, timeout: float | None = 600, poll_interval: float = 0.5
    ) -> Operation:
        """Poll until terminal, returning failed/interrupted results too.

        A polling timeout never cancels or repeats the underlying operation.
        """
        duration = _validate_timeout(timeout, "timeout")
        interval = _validate_timeout(poll_interval, "poll_interval")
        if interval is None:
            raise TypeError("poll_interval must be a positive number of seconds")
        deadline = time.monotonic() + duration if duration is not None else None
        id, current = self._identity(operation)
        while True:
            self._client._process.ensure_open()
            if current is not None and current.finished:
                return current
            try:
                current = self._control(
                    "status", current if current is not None else id, deadline=deadline
                )
            except VoltTimeoutError:
                if deadline is None or time.monotonic() < deadline:
                    raise
                self._wait_timeout(id, current)
            if current is not None and current.finished:
                return current
            remaining = deadline - time.monotonic() if deadline is not None else interval
            if remaining <= 0:
                self._wait_timeout(id, current)
            time.sleep(min(interval, remaining))


class AsyncUpdates(_UpdateState):
    def __init__(self, client: AsyncVolt) -> None:
        super().__init__()
        self._client = client

    @overload
    async def check(self, target: Literal["all"]) -> UpdateBatchResult: ...

    @overload
    async def check(self, target: Literal["app", "files", "roblox"] = "app") -> UpdateCheck: ...

    @overload
    async def check(self, target: str) -> UpdateCheck | UpdateBatchResult: ...

    async def check(self, target: str = "app") -> UpdateCheck | UpdateBatchResult:
        """Check without installing; app checks do not start a service."""
        data = await self._client._request("update", *self._target(target), "--check")
        return (
            parse_update_batch(data) if target == "all" else parse_check(read_object(data, "check"))
        )

    @overload
    async def apply(
        self, target: Literal["all"], *, on_progress: AsyncProgressCallback | None = None
    ) -> UpdateBatchResult: ...

    @overload
    async def apply(
        self,
        target: Literal["files", "roblox"],
        *,
        on_progress: AsyncProgressCallback | None = None,
    ) -> Operation: ...

    @overload
    async def apply(
        self, target: Literal["app"] = "app", *, on_progress: AsyncProgressCallback | None = None
    ) -> Operation | UpdateCheck: ...

    @overload
    async def apply(
        self, target: str, *, on_progress: AsyncProgressCallback | None = None
    ) -> Operation | UpdateCheck | UpdateBatchResult: ...

    async def apply(
        self, target: str = "app", *, on_progress: AsyncProgressCallback | None = None
    ) -> Operation | UpdateCheck | UpdateBatchResult:
        """Apply an update. App returns after handoff, or a check when already current.

        App updates close this installation's desktop and stop its service.
        All delegates Roblox/files/app ordering and dependent skips to the CLI.
        """
        data = await self._client._maintenance(
            "update", *self._target(target), on_progress=on_progress
        )
        if target == "all":
            return parse_update_batch(data)
        if "check" in data:
            return parse_check(data["check"])
        return parse_operation(read_object(data, "operation"))

    async def _control(
        self, action: str, operation: Operation | str, *, deadline: float | None = None
    ) -> Operation:
        id, previous = self._identity(operation)
        helper: Path | None = None
        if (
            previous is not None
            and previous.target == "app"
            and (
                not previous.finished
                or previous.phase in {"failed", "interrupted"}
                or action == "rollback"
            )
        ):
            helper = previous.status_executable
            if helper is not None and (not helper.is_absolute()):
                raise ValueError("status_executable must be an absolute executable path")
        try:
            try:
                data = await self._client._request(
                    "update", action, "--", id, executable=helper, deadline=deadline
                )
            except CliNotFoundError:
                if helper is None or action != "status":
                    raise
                data = await self._client._request("update", action, "--", id, deadline=deadline)
        except VoltError as error:
            if isinstance(error.result, Operation):
                self._remember(error.result)
            raise
        result = parse_operation(read_object(data, "operation"))
        self._remember(result)
        return result

    async def status(self, operation: Operation | str) -> Operation:
        """Read recorded state, using a saved helper while the CLI is replaced."""
        return await self._control("status", operation)

    async def cancel(self, operation: Operation | str) -> Operation:
        """Request safe cleanup; an app installer already handed off cannot be cancelled."""
        return await self._control("cancel", operation)

    async def rollback(self, operation: Operation | str) -> Operation:
        """Explicitly retry a pending Windows package rollback using its saved helper."""
        _, previous = self._identity(operation)
        return await self._control(
            "rollback", previous if previous is not None else await self.status(operation)
        )

    async def wait(
        self, operation: Operation | str, *, timeout: float | None = 600, poll_interval: float = 0.5
    ) -> Operation:
        """Poll until terminal, returning failed/interrupted results too.

        A polling timeout never cancels or repeats the underlying operation.
        """
        duration = _validate_timeout(timeout, "timeout")
        interval = _validate_timeout(poll_interval, "poll_interval")
        if interval is None:
            raise TypeError("poll_interval must be a positive number of seconds")
        deadline = time.monotonic() + duration if duration is not None else None
        id, current = self._identity(operation)
        while True:
            self._client._process.ensure_open()
            if current is not None and current.finished:
                return current
            try:
                current = await self._control(
                    "status", current if current is not None else id, deadline=deadline
                )
            except VoltTimeoutError:
                if deadline is None or time.monotonic() < deadline:
                    raise
                self._wait_timeout(id, current)
            if current is not None and current.finished:
                return current
            remaining = deadline - time.monotonic() if deadline is not None else interval
            if remaining <= 0:
                self._wait_timeout(id, current)
            await self._client._process.sleep_or_closed(min(interval, remaining))
