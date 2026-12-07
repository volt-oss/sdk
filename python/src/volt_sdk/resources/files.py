"""Inspect and maintain Volt Files for the selected Roblox installation."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .._maintenance_protocol import parse_installation, parse_operation
from .._protocol import read_object
from ..types import AsyncProgressCallback, InstallationStatus, Operation, ProgressEvent

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Files:
    def __init__(self, client: Volt) -> None:
        self._client = client

    def status(self) -> InstallationStatus:
        """Read the selected installation and individual file versions."""
        return parse_installation(read_object(self._client._request("files"), "installation"))

    def install(self, *, on_progress: Callable[[ProgressEvent], None] | None = None) -> Operation:
        """Install current releases. Running clients are rejected by the CLI."""
        return self._action("install", on_progress)

    def uninstall(self, *, on_progress: Callable[[ProgressEvent], None] | None = None) -> Operation:
        """Restore Roblox's original files, leaving games open."""
        return self._action("uninstall", on_progress)

    def restore(self, *, on_progress: Callable[[ProgressEvent], None] | None = None) -> Operation:
        """Restore compatible cached files; changed=False can mean no cache matched."""
        return self._action("restore", on_progress)

    def _action(self, action: str, callback: Callable[[ProgressEvent], None] | None) -> Operation:
        data = self._client._maintenance("files", action, on_progress=callback)
        return parse_operation(read_object(data, "operation"))


class AsyncFiles:
    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    async def status(self) -> InstallationStatus:
        """Read the selected installation and individual file versions."""
        return parse_installation(read_object(await self._client._request("files"), "installation"))

    async def install(self, *, on_progress: AsyncProgressCallback | None = None) -> Operation:
        """Install current releases. Running clients are rejected by the CLI."""
        return await self._action("install", on_progress)

    async def uninstall(self, *, on_progress: AsyncProgressCallback | None = None) -> Operation:
        """Restore Roblox's original files, leaving games open."""
        return await self._action("uninstall", on_progress)

    async def restore(self, *, on_progress: AsyncProgressCallback | None = None) -> Operation:
        """Restore compatible cached files; changed=False can mean no cache matched."""
        return await self._action("restore", on_progress)

    async def _action(self, action: str, callback: AsyncProgressCallback | None) -> Operation:
        data = await self._client._maintenance("files", action, on_progress=callback)
        return parse_operation(read_object(data, "operation"))
