"""Explicit lifecycle control of the shared background service."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._arguments import flag
from .._maintenance_protocol import parse_service
from ..types import ServiceStatus

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Service:
    def __init__(self, client: Volt) -> None:
        self._client = client

    def status(self) -> ServiceStatus:
        """Inspect an existing service, without starting it."""
        return parse_service(self._client._request("service"))

    def start(self) -> ServiceStatus:
        """Start or reuse the shared service."""
        return parse_service(self._client._request("service", "start"))

    def stop(self, *, wait: bool = False) -> ServiceStatus:
        """Stop the shared service, leaving games running; wait requests safe cleanup."""
        return parse_service(self._client._request("service", "stop", *flag("wait", wait)))


class AsyncService:
    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    async def status(self) -> ServiceStatus:
        """Inspect an existing service, without starting it."""
        return parse_service(await self._client._request("service"))

    async def start(self) -> ServiceStatus:
        """Start or reuse the shared service."""
        return parse_service(await self._client._request("service", "start"))

    async def stop(self, *, wait: bool = False) -> ServiceStatus:
        """Stop the shared service, leaving games running; wait requests safe cleanup."""
        return parse_service(await self._client._request("service", "stop", *flag("wait", wait)))
