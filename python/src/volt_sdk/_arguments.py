"""Small helpers for explicit targets and UTF-8/JSON command input."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path

from ._protocol import validate_id
from .types import JsonObject, JsonValue


def flag(name: str, enabled: bool) -> list[str]:
    if not isinstance(enabled, bool):
        raise TypeError(f"{name} must be a boolean")
    return [f"--{name.replace('_', '-')}"] if enabled else []


def _ids(values: Sequence[str], name: str) -> list[str]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise TypeError(f"{name} must be a sequence of string IDs, such as ['account-id']")
    if not values:
        raise ValueError(f"{name} must not be empty")
    for value in values:
        validate_id(value, name)
    return list(dict.fromkeys(values))


def account_selection(accounts: Sequence[str] | None, all: bool) -> list[str]:
    flag("all", all)
    if (accounts is not None) + all != 1:
        raise ValueError("Choose accounts=[...] or all=True")
    if all:
        return ["--all"]
    assert accounts is not None
    return ["--", *_ids(accounts, "accounts")]


def target_selection(
    accounts: Sequence[str] | None,
    clients: Sequence[str] | None,
    all: bool,
    *,
    positional_accounts: bool = False,
) -> list[str]:
    flag("all", all)
    if (accounts is not None) + (clients is not None) + all != 1:
        raise ValueError("Choose exactly one of accounts=[...], clients=[...], or all=True")
    if all:
        return ["--all"]
    if accounts is not None:
        ids = _ids(accounts, "accounts")
        return ["--", *ids] if positional_accounts else [f"--account={id}" for id in ids]
    assert clients is not None
    return [f"--client={id}" for id in _ids(clients, "clients")]


def path_argument(path: str | Path) -> str:
    value = os.fspath(path)
    if not value or "\0" in value:
        raise ValueError("path must be nonempty and contain no null bytes")
    return value


def json_argument(value: JsonValue) -> str:
    """Quote even strings that look like JSON values, preserving their type."""
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def text_input(value: str, *, name: str = "document", limit: int = 16 * 1024 * 1024) -> bytes:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be UTF-8 text")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{name} must be valid UTF-8 text") from None
    if len(encoded) > limit:
        raise ValueError(f"{name} exceeds the CLI's {limit}-byte input limit")
    return encoded


def document_input(document: JsonObject | str) -> bytes:
    if not isinstance(document, (dict, str)):
        raise TypeError("document must be a JSON object or UTF-8 text")
    return text_input(document if isinstance(document, str) else json_argument(document))
