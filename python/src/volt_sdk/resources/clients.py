"""Read Roblox client snapshots."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._protocol import parse_client, parse_clients, read_object, validate_id
from ..types import Client

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Clients:
    """Client reads can start the shared Volt service automatically."""

    def __init__(self, client: Volt) -> None:
        self._client = client

    def list(self) -> list[Client]:
        """Return available client snapshots, including disconnected clients."""
        return parse_clients(self._client._request("clients"))

    def get(self, client_id: str) -> Client:
        """Read one exact client ID, raising TargetError if it does not exist."""
        validate_id(client_id, "client_id")
        data = self._client._request("clients", "--", client_id)
        return parse_client(read_object(data, "client"), "data.client")


class AsyncClients:
    """Client reads can start the shared Volt service automatically."""

    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    async def list(self) -> list[Client]:
        """Return available client snapshots, including disconnected clients."""
        return parse_clients(await self._client._request("clients"))

    async def get(self, client_id: str) -> Client:
        """Read one exact client ID, raising TargetError if it does not exist."""
        validate_id(client_id, "client_id")
        data = await self._client._request("clients", "--", client_id)
        return parse_client(read_object(data, "client"), "data.client")
