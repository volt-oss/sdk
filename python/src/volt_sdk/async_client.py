"""The public asyncio Volt client."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType

from ._arguments import account_selection, flag, path_argument, target_selection, text_input
from ._async_process import AsyncCliProcess, finish_cleanup
from ._async_stream import AsyncStream
from ._maintenance_protocol import parse_operation, parse_progress
from ._protocol import (
    decode_result,
    parse_auth,
    parse_batch,
    parse_ready,
    parse_status,
    read_object,
    validate_id,
)
from .errors import VoltError
from .resources.accounts import AsyncAccounts
from .resources.clients import AsyncClients
from .resources.files import AsyncFiles
from .resources.logs import AsyncLogs
from .resources.roblox import AsyncRoblox
from .resources.service import AsyncService
from .resources.settings import AsyncSettings
from .resources.updates import AsyncUpdates
from .types import (
    AsyncProgressCallback,
    AuthState,
    BatchResult,
    JsonObject,
    Operation,
    ReadyResult,
    Status,
    UpdateBatchResult,
)


class AsyncVolt:
    """Use Volt through your installed CLI and shared desktop session.

    Construction is passive; the executable is discovered on the first call.
    Use ``async with AsyncVolt() as volt``, or await ``close()`` when finished.

    Args:
        executable: Path or command name; defaults to ``volt`` on PATH.
        timeout: CLI request timeout in seconds, rounded up to milliseconds.
            None preserves the CLI default. This is not an overall deadline.
        process_timeout: Optional overall deadline in seconds for each child
            process. A deadline kills only that CLI process, not the service.
        cwd: Working directory for CLI calls; defaults to the caller's directory.
    """

    def __init__(
        self,
        *,
        executable: str | Path | None = None,
        timeout: float | None = None,
        process_timeout: float | None = None,
        cwd: str | Path | None = None,
    ) -> None:
        self._process = AsyncCliProcess(
            executable=executable, timeout=timeout, process_timeout=process_timeout, cwd=cwd
        )
        self.accounts = AsyncAccounts(self)
        self.clients = AsyncClients(self)
        self.settings = AsyncSettings(self)
        self.logs = AsyncLogs(self)
        self.files = AsyncFiles(self)
        self.roblox = AsyncRoblox(self)
        self.service = AsyncService(self)
        self.updates = AsyncUpdates(self)

    async def __aenter__(self) -> AsyncVolt:
        self._process.ensure_open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        """Close this client and its CLI children, leaving the shared service running."""
        await self._process.close()

    async def status(self) -> Status:
        """Inspect service and cached login state without starting the service."""
        return parse_status(await self._request("status"))

    async def login(self, username: str | None = None, password: str | None = None) -> AuthState:
        """Log in to the shared session, passing a password only through stdin.

        Omit both credentials only for a no-auth CLI build. Normal builds return
        a missing-input error instead of prompting. Password spaces are preserved.
        """
        if username is None and password is None:
            return parse_auth(await self._request("login"))
        if username is None or password is None:
            raise ValueError("Supply both username and password")
        validate_id(username, "username")
        if not isinstance(password, str):
            raise TypeError("password must be a string")
        if not password or any(character in password for character in "\r\n\x00"):
            raise ValueError("password must be one nonempty line without null bytes")
        stdin = text_input(password + "\n", name="password", limit=16 * 1024)
        return parse_auth(
            await self._request("login", f"--username={username}", "--password-stdin", input=stdin)
        )

    async def logout(self) -> AuthState:
        """Clear the shared session; errors retain the resulting local state."""
        return parse_auth(await self._request("logout"))

    async def whoami(self) -> AuthState:
        """Verify the saved session; an offline result does not prove validity."""
        return parse_auth(await self._request("whoami"))

    async def launch(
        self,
        *,
        accounts: Sequence[str] | None = None,
        all: bool = False,
        place_id: str | None = None,
        private_server: str | None = None,
        wait: bool = False,
    ) -> BatchResult:
        """Launch saved accounts; wait=True waits for connection, not script completion.

        private_server='none' chooses a public server. Omitting an override keeps
        saved defaults. A timeout does not undo an accepted launch.
        """
        options = flag("wait", wait)
        for name, value in [("place", place_id), ("private-server", private_server)]:
            if value is not None:
                validate_id(value, name)
                options.append(f"--{name}={value}")
        return parse_batch(
            await self._request("launch", *options, *account_selection(accounts, all))
        )

    async def relaunch(self, account_id: str, *, wait: bool = False) -> BatchResult:
        """Stop and launch one saved account, optionally waiting for connection."""
        validate_id(account_id, "account_id")
        return parse_batch(await self._request("relaunch", *flag("wait", wait), "--", account_id))

    async def wait(self, *, account: str | None = None, client: str | None = None) -> ReadyResult:
        """Wait for exactly one account/client to connect, without launching it."""
        if (account is not None) + (client is not None) != 1:
            raise ValueError("Choose exactly one of account=... or client=...")
        if account is not None:
            validate_id(account, "account")
            arguments = ["--", account]
        else:
            assert client is not None
            validate_id(client, "client")
            arguments = [f"--client={client}"]
        return parse_ready(await self._request("wait", *arguments))

    async def run(
        self,
        source: str,
        *,
        accounts: Sequence[str] | None = None,
        clients: Sequence[str] | None = None,
        all: bool = False,
    ) -> BatchResult:
        """Send UTF-8 source through stdin. Sent confirms delivery, not completion.

        all=True selects all connected clients. The CLI resolves targets once.
        """
        targets = target_selection(accounts, clients, all)
        return parse_batch(
            await self._request("run", "--stdin", *targets, input=text_input(source, name="source"))
        )

    async def run_file(
        self,
        path: str | Path,
        *,
        accounts: Sequence[str] | None = None,
        clients: Sequence[str] | None = None,
        all: bool = False,
    ) -> BatchResult:
        """Send a script file; relative paths use the configured CLI cwd."""
        targets = target_selection(accounts, clients, all)
        return parse_batch(await self._request("run", *targets, "--", path_argument(path)))

    async def stop(
        self,
        *,
        accounts: Sequence[str] | None = None,
        clients: Sequence[str] | None = None,
        all: bool = False,
        wait: bool = False,
    ) -> BatchResult:
        """Stop selected instances and cancel their pending account launches.

        all=True selects all saved accounts, including pending launches.
        wait=True waits for process exit and client-state cleanup within the CLI timeout.
        """
        targets = target_selection(accounts, clients, all, positional_accounts=True)
        return parse_batch(await self._request("stop", *flag("wait", wait), *targets))

    def events(self) -> AsyncStream:
        """Return a lazy public-event subscription for async with and async for."""
        self._process.check_open()
        return AsyncStream(self._process, ("events",))

    async def _request(
        self,
        *arguments: str,
        input: bytes | None = None,
        executable: str | Path | None = None,
        deadline: float | None = None,
    ) -> JsonObject:
        return decode_result(
            await self._process.run(
                *arguments, input=input, executable=executable, deadline=deadline
            )
        )

    async def _maintenance(
        self, *arguments: str, on_progress: AsyncProgressCallback | None = None
    ) -> JsonObject:
        if on_progress is not None and (not callable(on_progress)):
            raise TypeError("on_progress must be callable or None")
        active: str | None = None
        callback_failed = False

        async def progress(line: bytes) -> None:
            nonlocal active, callback_failed
            sample = parse_progress(line)
            if sample is None:
                return
            active = sample.id if sample.phase not in {"succeeded", "failed", "cancelled"} else None
            if on_progress is not None:
                try:
                    result = on_progress(sample)
                    if inspect.isawaitable(result):
                        await result
                except BaseException:
                    callback_failed = True
                    raise

        try:
            data = decode_result(await self._process.run_progress(*arguments, on_stderr=progress))
            self.updates._remember_data(data)
            return data
        except BaseException as error:
            if isinstance(error, VoltError):
                if isinstance(error.result, Operation):
                    self.updates._remember(error.result)
                elif isinstance(error.result, UpdateBatchResult):
                    for result in error.result.results:
                        if result.operation is not None:
                            self.updates._remember(result.operation)
            interrupted = (
                isinstance(error, (asyncio.CancelledError, KeyboardInterrupt))
                or callback_failed
                or (
                    isinstance(error, VoltError)
                    and error.code
                    in {
                        "PROCESS_TIMEOUT",
                        "INVALID_RESPONSE",
                        "UNSUPPORTED_SCHEMA",
                        "CLI_IO_FAILED",
                    }
                )
            )
            if active is not None and interrupted:

                async def cancel_known(failure: BaseException, operation_id: str) -> None:
                    try:
                        cleanup = await self._request(
                            "update", "cancel", "--", operation_id, deadline=time.monotonic() + 6
                        )
                        state = parse_operation(read_object(cleanup, "operation"))
                        self.updates._remember(state)
                        if isinstance(failure, VoltError):
                            if failure.data is None:
                                failure.data = cleanup
                            failure.result = state
                    except VoltError:
                        if isinstance(failure, VoltError) and failure.data is None:
                            failure.data = {"operationId": operation_id, "outcome": "unknown"}

                await finish_cleanup(
                    asyncio.create_task(
                        cancel_known(error, active), name="volt-async-install-cancel"
                    )
                )
            raise
