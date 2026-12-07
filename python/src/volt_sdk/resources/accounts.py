"""Read saved Roblox accounts."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from .._arguments import account_selection, json_argument, path_argument, text_input
from .._protocol import (
    parse_account,
    parse_accounts,
    parse_batch,
    parse_import,
    read_object,
    validate_id,
)
from ..types import Account, AccountImportResult, BatchResult, JsonValue
from .config import AccountConfig, AsyncAccountConfig

if TYPE_CHECKING:
    from ..async_client import AsyncVolt
    from ..client import Volt


class Accounts:
    """Account reads can start the shared Volt service automatically."""

    def __init__(self, client: Volt) -> None:
        self._client = client
        self.config = AccountConfig(client)

    def list(self) -> list[Account]:
        """Return all saved accounts, or an empty list when none are saved."""
        return parse_accounts(self._client._request("accounts"))

    def get(self, account_id: str) -> Account:
        """Read one exact account ID, raising TargetError if it does not exist."""
        validate_id(account_id, "account_id")
        data = self._client._request("accounts", "--", account_id)
        return parse_account(read_object(data, "account"), "data.account")

    def import_data(self, document: str) -> AccountImportResult:
        """Import cookie text through stdin; failures retain counts and line errors."""
        data = self._client._request("accounts", "import", "--stdin", input=text_input(document))
        return parse_import(data)

    def import_file(self, path: str | Path) -> AccountImportResult:
        """Import a UTF-8 cookie file, relative to the configured CLI cwd."""
        data = self._client._request("accounts", "import", f"--file={path_argument(path)}")
        return parse_import(data)

    def check(self, *, accounts: Sequence[str] | None = None, all: bool = False) -> BatchResult:
        """Verify cookies for saved accounts; mixed outcomes raise PartialFailureError."""
        return parse_batch(
            self._client._request("accounts", "check", *account_selection(accounts, all))
        )

    def set(self, account_id: str, key: str, value: JsonValue) -> Account:
        """Patch one CLI field: alias/label, notes, group, autoRelaunch, or private server."""
        validate_id(account_id, "account_id")
        validate_id(key, "key")
        data = self._client._request("accounts", "set", "--", account_id, key, json_argument(value))
        return parse_account(read_object(data, "account"), "data.account")

    def remove(self, *, accounts: Sequence[str] | None = None, all: bool = False) -> BatchResult:
        """Remove saved accounts; running accounts must be stopped first."""
        return parse_batch(
            self._client._request("accounts", "remove", *account_selection(accounts, all))
        )


class AsyncAccounts:
    """Account reads can start the shared Volt service automatically."""

    def __init__(self, client: AsyncVolt) -> None:
        self._client = client
        self.config = AsyncAccountConfig(client)

    async def list(self) -> list[Account]:
        """Return all saved accounts, or an empty list when none are saved."""
        return parse_accounts(await self._client._request("accounts"))

    async def get(self, account_id: str) -> Account:
        """Read one exact account ID, raising TargetError if it does not exist."""
        validate_id(account_id, "account_id")
        data = await self._client._request("accounts", "--", account_id)
        return parse_account(read_object(data, "account"), "data.account")

    async def import_data(self, document: str) -> AccountImportResult:
        """Import cookie text through stdin; failures retain counts and line errors."""
        data = await self._client._request(
            "accounts", "import", "--stdin", input=text_input(document)
        )
        return parse_import(data)

    async def import_file(self, path: str | Path) -> AccountImportResult:
        """Import a UTF-8 cookie file, relative to the configured CLI cwd."""
        data = await self._client._request("accounts", "import", f"--file={path_argument(path)}")
        return parse_import(data)

    async def check(
        self, *, accounts: Sequence[str] | None = None, all: bool = False
    ) -> BatchResult:
        """Verify cookies for saved accounts; mixed outcomes raise PartialFailureError."""
        return parse_batch(
            await self._client._request("accounts", "check", *account_selection(accounts, all))
        )

    async def set(self, account_id: str, key: str, value: JsonValue) -> Account:
        """Patch one CLI field: alias/label, notes, group, autoRelaunch, or private server."""
        validate_id(account_id, "account_id")
        validate_id(key, "key")
        data = await self._client._request(
            "accounts", "set", "--", account_id, key, json_argument(value)
        )
        return parse_account(read_object(data, "account"), "data.account")

    async def remove(
        self, *, accounts: Sequence[str] | None = None, all: bool = False
    ) -> BatchResult:
        """Remove saved accounts; running accounts must be stopped first."""
        return parse_batch(
            await self._client._request("accounts", "remove", *account_selection(accounts, all))
        )
