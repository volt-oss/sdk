"""Launch defaults, groups, and private servers shared with the desktop."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, overload

from .._arguments import document_input, flag, json_argument, path_argument
from .._protocol import parse_export, read_object, read_value, validate_id
from ..types import ExportResult, JsonObject, JsonValue

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class AccountConfig:
    """Configuration reads redact server links/codes unless include_secrets=True."""

    def __init__(self, client: Volt) -> None:
        self._client = client

    @overload
    def get(self, key: None = None, *, include_secrets: bool = False) -> JsonObject: ...

    @overload
    def get(self, key: str, *, include_secrets: bool = False) -> JsonValue: ...

    def get(self, key: str | None = None, *, include_secrets: bool = False) -> JsonValue:
        options = flag("include_secrets", include_secrets)
        if key is not None:
            validate_id(key, "key")
            return read_value(
                self._client._request("accounts", "config", "get", *options, "--", key)
            )
        return read_object(
            self._client._request("accounts", "config", "get", *options), "configuration"
        )

    def set(self, key: str, value: JsonValue) -> JsonObject:
        """Patch one dotted key. Use imports for documents containing secrets."""
        validate_id(key, "key")
        data = self._client._request("accounts", "config", "set", "--", key, json_argument(value))
        return read_object(data, "configuration")

    def import_data(self, document: JsonObject | str) -> JsonObject:
        """Import through stdin, preserving CLI revision checks and redaction rules."""
        data = self._client._request(
            "accounts", "config", "import", "--stdin", input=document_input(document)
        )
        return read_object(data, "configuration")

    def import_file(self, path: str | Path) -> JsonObject:
        """Import a complete backup from a UTF-8 file; redacted backups are rejected."""
        data = self._client._request(
            "accounts", "config", "import", f"--file={path_argument(path)}"
        )
        return read_object(data, "configuration")

    def export(self, *, include_secrets: bool = False) -> JsonObject:
        """Read a configuration document; include_secrets=True makes a complete backup."""
        data = self._client._request(
            "accounts", "config", "export", *flag("include_secrets", include_secrets)
        )
        return read_object(data, "configuration")

    def export_file(self, path: str | Path, *, include_secrets: bool = False) -> ExportResult:
        """Atomically export configuration, retaining the CLI's redaction indicator."""
        data = self._client._request(
            "accounts",
            "config",
            "export",
            f"--file={path_argument(path)}",
            *flag("include_secrets", include_secrets),
        )
        return parse_export(data)


class AsyncAccountConfig:
    """Configuration reads redact server links/codes unless include_secrets=True."""

    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    @overload
    async def get(self, key: None = None, *, include_secrets: bool = False) -> JsonObject: ...

    @overload
    async def get(self, key: str, *, include_secrets: bool = False) -> JsonValue: ...

    async def get(self, key: str | None = None, *, include_secrets: bool = False) -> JsonValue:
        options = flag("include_secrets", include_secrets)
        if key is not None:
            validate_id(key, "key")
            return read_value(
                await self._client._request("accounts", "config", "get", *options, "--", key)
            )
        return read_object(
            await self._client._request("accounts", "config", "get", *options), "configuration"
        )

    async def set(self, key: str, value: JsonValue) -> JsonObject:
        """Patch one dotted key. Use imports for documents containing secrets."""
        validate_id(key, "key")
        data = await self._client._request(
            "accounts", "config", "set", "--", key, json_argument(value)
        )
        return read_object(data, "configuration")

    async def import_data(self, document: JsonObject | str) -> JsonObject:
        """Import through stdin, preserving CLI revision checks and redaction rules."""
        data = await self._client._request(
            "accounts", "config", "import", "--stdin", input=document_input(document)
        )
        return read_object(data, "configuration")

    async def import_file(self, path: str | Path) -> JsonObject:
        """Import a complete backup from a UTF-8 file; redacted backups are rejected."""
        data = await self._client._request(
            "accounts", "config", "import", f"--file={path_argument(path)}"
        )
        return read_object(data, "configuration")

    async def export(self, *, include_secrets: bool = False) -> JsonObject:
        """Read a configuration document; include_secrets=True makes a complete backup."""
        data = await self._client._request(
            "accounts", "config", "export", *flag("include_secrets", include_secrets)
        )
        return read_object(data, "configuration")

    async def export_file(self, path: str | Path, *, include_secrets: bool = False) -> ExportResult:
        """Atomically export configuration, retaining the CLI's redaction indicator."""
        data = await self._client._request(
            "accounts",
            "config",
            "export",
            f"--file={path_argument(path)}",
            *flag("include_secrets", include_secrets),
        )
        return parse_export(data)
