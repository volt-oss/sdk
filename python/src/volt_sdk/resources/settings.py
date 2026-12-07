"""Read and patch shared client settings through the CLI."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .._arguments import document_input, flag, json_argument, path_argument
from .._protocol import (
    parse_changes,
    parse_export,
    parse_settings,
    read_object,
    read_value,
    validate_id,
)
from ..types import ExportResult, JsonObject, JsonValue, Setting, SettingsChanges

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Settings:
    """Settings names, validation, and relaunch hints come from the installed CLI."""

    def __init__(self, client: Volt) -> None:
        self._client = client

    def list(self) -> list[Setting]:
        """Read values and CLI-supplied descriptions, defaults, and limits."""
        return parse_settings(self._client._request("settings"))

    def get(self, key: str) -> JsonValue:
        """Read a native JSON value by its exact CLI setting name."""
        validate_id(key, "key")
        return read_value(self._client._request("settings", "get", "--", key))

    def set(self, key: str, value: JsonValue) -> SettingsChanges:
        """Patch one key, preserving unrelated concurrent edits."""
        validate_id(key, "key")
        return parse_changes(
            self._client._request("settings", "set", "--", key, json_argument(value))
        )

    def import_data(self, document: JsonObject | str) -> SettingsChanges:
        """Import through stdin. STALE_STATE is surfaced without retrying the write."""
        return parse_changes(
            self._client._request("settings", "import", "--stdin", input=document_input(document))
        )

    def import_file(self, path: str | Path) -> SettingsChanges:
        """Let the CLI capture its revision before reading a settings file."""
        return parse_changes(
            self._client._request("settings", "import", f"--file={path_argument(path)}")
        )

    def export(self) -> JsonObject:
        """Read a plain settings document suitable for import_data()."""
        return read_object(self._client._request("settings", "export"), "settings")

    def export_file(self, path: str | Path) -> ExportResult:
        """Export a document using the CLI's atomic file replacement."""
        return parse_export(
            self._client._request("settings", "export", f"--file={path_argument(path)}")
        )

    def reset(self, *, confirm: bool = False) -> SettingsChanges:
        """Reset shared settings; confirm=True supplies the CLI's explicit confirmation."""
        options = flag("yes", confirm)
        return parse_changes(self._client._request("settings", "reset", *options))


class AsyncSettings:
    """Settings names, validation, and relaunch hints come from the installed CLI."""

    def __init__(self, client: AsyncVolt) -> None:
        self._client = client

    async def list(self) -> list[Setting]:
        """Read values and CLI-supplied descriptions, defaults, and limits."""
        return parse_settings(await self._client._request("settings"))

    async def get(self, key: str) -> JsonValue:
        """Read a native JSON value by its exact CLI setting name."""
        validate_id(key, "key")
        return read_value(await self._client._request("settings", "get", "--", key))

    async def set(self, key: str, value: JsonValue) -> SettingsChanges:
        """Patch one key, preserving unrelated concurrent edits."""
        validate_id(key, "key")
        return parse_changes(
            await self._client._request("settings", "set", "--", key, json_argument(value))
        )

    async def import_data(self, document: JsonObject | str) -> SettingsChanges:
        """Import through stdin. STALE_STATE is surfaced without retrying the write."""
        return parse_changes(
            await self._client._request(
                "settings", "import", "--stdin", input=document_input(document)
            )
        )

    async def import_file(self, path: str | Path) -> SettingsChanges:
        """Let the CLI capture its revision before reading a settings file."""
        return parse_changes(
            await self._client._request("settings", "import", f"--file={path_argument(path)}")
        )

    async def export(self) -> JsonObject:
        """Read a plain settings document suitable for import_data()."""
        return read_object(await self._client._request("settings", "export"), "settings")

    async def export_file(self, path: str | Path) -> ExportResult:
        """Export a document using the CLI's atomic file replacement."""
        return parse_export(
            await self._client._request("settings", "export", f"--file={path_argument(path)}")
        )

    async def reset(self, *, confirm: bool = False) -> SettingsChanges:
        """Reset shared settings; confirm=True supplies the CLI's explicit confirmation."""
        options = flag("yes", confirm)
        return parse_changes(await self._client._request("settings", "reset", *options))
