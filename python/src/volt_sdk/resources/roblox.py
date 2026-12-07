"""Inspect and maintain the Roblox installation selected by Volt."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from .._arguments import path_argument
from .._maintenance_protocol import parse_operation, parse_roblox_status
from .._protocol import read_object
from ..types import AsyncProgressCallback, Operation, ProgressEvent, RobloxStatus

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Roblox:
    def __init__(self, client: Volt) -> None:
        self._client = client

    def status(self) -> RobloxStatus:
        """Read selection and support; None preserves an unavailable support check."""
        return parse_roblox_status(self._client._request("roblox"))

    def install(self, *, on_progress: Callable[[ProgressEvent], None] | None = None) -> Operation:
        """Install the Roblox build supported by Volt."""
        return self._action("install", on_progress=on_progress)

    def use(
        self, path: str | Path, *, on_progress: Callable[[ProgressEvent], None] | None = None
    ) -> Operation:
        """Select a validated installation folder, relative to CLI cwd."""
        return self._action("use", "--", path_argument(path), on_progress=on_progress)

    def launch(self, *, on_progress: Callable[[ProgressEvent], None] | None = None) -> Operation:
        """Launch the selected installation; result.pid contains its process ID."""
        return self._action("launch", on_progress=on_progress)

    def _action(
        self, *arguments: str, on_progress: Callable[[ProgressEvent], None] | None
    ) -> Operation:
        data = self._client._maintenance("roblox", *arguments, on_progress=on_progress)
        return parse_operation(read_object(data, "operation"))


class AsyncRoblox:
    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    async def status(self) -> RobloxStatus:
        """Read selection and support; None preserves an unavailable support check."""
        return parse_roblox_status(await self._client._request("roblox"))

    async def install(self, *, on_progress: AsyncProgressCallback | None = None) -> Operation:
        """Install the Roblox build supported by Volt."""
        return await self._action("install", on_progress=on_progress)

    async def use(
        self, path: str | Path, *, on_progress: AsyncProgressCallback | None = None
    ) -> Operation:
        """Select a validated installation folder, relative to CLI cwd."""
        return await self._action("use", "--", path_argument(path), on_progress=on_progress)

    async def launch(self, *, on_progress: AsyncProgressCallback | None = None) -> Operation:
        """Launch the selected installation; result.pid contains its process ID."""
        return await self._action("launch", on_progress=on_progress)

    async def _action(
        self, *arguments: str, on_progress: AsyncProgressCallback | None
    ) -> Operation:
        data = await self._client._maintenance("roblox", *arguments, on_progress=on_progress)
        return parse_operation(read_object(data, "operation"))
