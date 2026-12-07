"""Decode version 1 CLI envelopes and core workflow results."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import cast

from ._process import CommandResult
from .errors import (
    AuthenticationError,
    CliExecutionError,
    PartialFailureError,
    ProtocolError,
    TargetError,
    VoltCancelledError,
    VoltError,
    VoltTimeoutError,
)
from .types import (
    Account,
    AccountImportResult,
    AccountResourceUsage,
    AuthState,
    BatchResult,
    Client,
    ErrorInfo,
    ExportResult,
    ImportFailure,
    JsonObject,
    JsonValue,
    ReadyResult,
    ServiceInfo,
    ServiceStatus,
    Setting,
    SettingsChanges,
    Status,
    TargetResult,
    User,
    VoltPaths,
)


class _Object:
    """Small field reader that reports malformed public data at its JSON path."""

    def __init__(self, value: JsonValue, path: str) -> None:
        if not isinstance(value, dict):
            raise ProtocolError(
                f"Expected an object at {path}.", code="INVALID_RESPONSE", data=value
            )
        self.data = value
        self.path = path

    def value(self, key: str) -> JsonValue:
        if key not in self.data:
            self._invalid(key, "a field")
        return self.data[key]

    def _invalid(self, key: str, expected: str) -> None:
        raise ProtocolError(
            f"Expected {expected} at {self.path}.{key}.",
            code="INVALID_RESPONSE",
            data=self.data,
        )

    def string(self, key: str, *, nullable: bool = False) -> str | None:
        value = self.value(key)
        if value is None and nullable:
            return None
        if not isinstance(value, str):
            self._invalid(key, "a string" + (" or null" if nullable else ""))
        return cast(str, value)

    def text(self, key: str) -> str:
        return cast(str, self.string(key))

    def integer(self, key: str, *, nullable: bool = False) -> int | None:
        value = self.value(key)
        if value is None and nullable:
            return None
        if type(value) is not int:
            self._invalid(key, "an integer" + (" or null" if nullable else ""))
        return cast(int, value)

    def count(self, key: str) -> int:
        return cast(int, self.integer(key))

    def number(self, key: str) -> float | None:
        value = self.value(key)
        if value is None:
            return None
        if type(value) not in {int, float}:
            self._invalid(key, "a finite number or null")
        try:
            number = float(cast(float, value))
        except OverflowError:
            self._invalid(key, "a finite number or null")
        if not math.isfinite(number):
            self._invalid(key, "a finite number or null")
        return number

    def boolean(self, key: str) -> bool:
        value = self.value(key)
        if type(value) is not bool:
            self._invalid(key, "a boolean")
        return cast(bool, value)

    def object(self, key: str) -> _Object:
        return _Object(self.value(key), f"{self.path}.{key}")

    def array(self, key: str) -> list[JsonValue]:
        value = self.value(key)
        if not isinstance(value, list):
            self._invalid(key, "an array")
        return cast(list[JsonValue], value)


def _invalid_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def decode_result(result: CommandResult, *, streaming: bool = False) -> JsonObject:
    """Validate one result envelope, then return its data or raise its error."""
    stderr = result.stderr.decode("utf-8", errors="replace")
    try:
        value = cast(
            JsonValue,
            json.loads(result.stdout.decode("utf-8"), parse_constant=_invalid_constant),
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        if result.exit_code != 0:
            raise CliExecutionError(
                f"Volt exited with code {result.exit_code} without a valid JSON result.",
                code="CLI_EXITED",
                exit_code=result.exit_code,
                stderr=stderr,
            ) from error
        raise ProtocolError(
            "Volt did not return one valid UTF-8 JSON result.",
            code="INVALID_RESPONSE",
            exit_code=None if streaming else result.exit_code,
            stderr=stderr,
        ) from error
    try:
        envelope = _Object(value, "result")
        version = envelope.count("schemaVersion")
        if version != 1:
            raise ProtocolError(
                f"Unsupported Volt CLI schema version {version}; this SDK supports version 1.",
                code="UNSUPPORTED_SCHEMA",
            )
        ok = envelope.boolean("ok")
        data = envelope.value("data")
        error_value = envelope.value("error")
        if ok:
            if (not streaming and result.exit_code != 0) or error_value is not None:
                raise ProtocolError(
                    "Volt's success result conflicts with its error or exit code.",
                    code="INVALID_RESPONSE",
                )
            return _Object(data, "data").data
        error_object = _Object(error_value, "result.error")
        code, message = error_object.text("code"), error_object.text("message")
        if result.exit_code == 0 and not streaming:
            raise ProtocolError(
                "Volt returned an error result with a successful exit code.",
                code="INVALID_RESPONSE",
            )
    except ProtocolError as error:
        error.exit_code = None if streaming else result.exit_code
        error.stderr = stderr
        error.data = value
        raise
    error_type = _error_type(code, result.exit_code)
    failure = error_type(
        message,
        code=code,
        exit_code=None if streaming else result.exit_code,
        data=data,
        stderr=stderr,
    )
    if isinstance(data, dict):
        # Preserve the original CLI error even if its optional state is malformed.
        try:
            if "operation" in data:
                from ._maintenance_protocol import parse_operation

                failure.result = parse_operation(data["operation"])
            elif "results" in data:
                rows = data["results"]
                if isinstance(rows, list) and any(
                    isinstance(row, dict) and "target" in row for row in rows
                ):
                    from ._maintenance_protocol import parse_update_batch

                    failure.result = parse_update_batch(data)
                else:
                    failure.result = parse_batch(data)
            elif {"imported", "updated", "failed"} <= data.keys():
                failure.result = parse_import(data)
            elif {"status", "user", "checked"} <= data.keys():
                failure.result = parse_auth(data)
        except ProtocolError:
            pass
    raise failure


def _error_type(code: str, exit_code: int) -> type[VoltError]:
    by_code: dict[str, type[VoltError]] = {
        "LOGIN_REQUIRED": AuthenticationError,
        "SESSION_EXPIRED": AuthenticationError,
        "ACCOUNT_NOT_FOUND": TargetError,
        "CLIENT_NOT_FOUND": TargetError,
        "CLIENT_NOT_READY": TargetError,
        "NO_TARGETS": TargetError,
        "TIMEOUT": VoltTimeoutError,
        "PARTIAL_FAILURE": PartialFailureError,
        "CANCELLED": VoltCancelledError,
    }
    by_exit: dict[int, type[VoltError]] = {
        3: AuthenticationError,
        4: TargetError,
        5: VoltTimeoutError,
        6: PartialFailureError,
        130: VoltCancelledError,
    }
    return by_code.get(code, by_exit.get(exit_code, VoltError))


def validate_id(value: str, name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip() or "\0" in value:
        raise ValueError(f"{name} must be nonempty and contain no null bytes")


def read_object(data: JsonObject, key: str) -> JsonObject:
    return _Object(data, "data").object(key).data


def parse_status(data: JsonObject) -> Status:
    root = _Object(data, "data")
    paths, service, login = root.object("paths"), root.object("service"), root.object("login")
    info_value = service.value("info")
    info = _Object(info_value, "data.service.info") if info_value is not None else None
    return Status(
        version=root.text("version"),
        channel=root.text("channel"),
        paths=VoltPaths(
            data=Path(paths.text("data")),
            workspace=Path(paths.text("workspace")),
            scripts=Path(paths.text("scripts")),
            autoexec=Path(paths.text("autoexec")),
            roblox_versions=Path(paths.text("robloxVersions")),
        ),
        service=ServiceStatus(
            state=service.text("state"),
            info=ServiceInfo(pid=info.count("pid")) if info is not None else None,
        ),
        login=parse_auth(login.data, "data.login"),
        client_count=root.integer("clientCount", nullable=True),
    )


def parse_account(value: JsonValue, path: str) -> Account:
    account = _Object(value, path)
    usage_value = account.value("resourceUsage")
    usage = _Object(usage_value, f"{path}.resourceUsage") if usage_value is not None else None
    return Account(
        id=account.text("id"),
        user_id=account.text("userId"),
        username=account.text("username"),
        display_name=account.text("displayName"),
        alias=account.text("alias"),
        group=account.text("group"),
        notes=account.text("notes"),
        cookie_status=account.text("cookieStatus"),
        last_check_at_ms=account.integer("lastCheckAtMs", nullable=True),
        last_launch_at_ms=account.integer("lastLaunchAtMs", nullable=True),
        auto_relaunch=account.boolean("autoRelaunch"),
        assigned_private_server_id=account.string("assignedPrivateServerId", nullable=True),
        active_pid=account.integer("activePid", nullable=True),
        connection_status=account.text("connectionStatus"),
        resource_usage=AccountResourceUsage(
            pid=usage.count("pid"),
            memory_bytes=usage.count("memoryBytes"),
            memory_percent_of_machine=usage.number("memoryPercentOfMachine"),
            cpu_percent_of_machine=usage.number("cpuPercentOfMachine"),
            sampled_at_ms=usage.count("sampledAtMs"),
        )
        if usage is not None
        else None,
        created_at_ms=account.count("createdAtMs"),
        updated_at_ms=account.count("updatedAtMs"),
    )


def parse_accounts(data: JsonObject) -> list[Account]:
    return [
        parse_account(account, f"data.accounts[{index}]")
        for index, account in enumerate(_Object(data, "data").array("accounts"))
    ]


def parse_client(value: JsonValue, path: str) -> Client:
    client = _Object(value, path)
    return Client(
        id=client.text("id"),
        name=client.text("name"),
        state=client.text("state"),
        user_id=client.string("userId", nullable=True),
        username=client.string("username", nullable=True),
        display_name=client.string("displayName", nullable=True),
    )


def parse_clients(data: JsonObject) -> list[Client]:
    return [
        parse_client(client, f"data.clients[{index}]")
        for index, client in enumerate(_Object(data, "data").array("clients"))
    ]


def parse_auth(data: JsonObject, path: str = "data") -> AuthState:
    auth = _Object(data, path)
    user_value = auth.value("user")
    user = _Object(user_value, f"{path}.user") if user_value is not None else None
    return AuthState(
        status=auth.text("status"),
        checked=auth.boolean("checked"),
        user=User(
            id=user.text("id"),
            username=user.text("username"),
            email=user.text("email"),
            role=user.text("role"),
        )
        if user is not None
        else None,
    )


def parse_batch(data: JsonObject) -> BatchResult:
    results = []
    for index, value in enumerate(_Object(data, "data").array("results")):
        target = _Object(value, f"data.results[{index}]")
        # Different commands omit different optional target details.
        target = _Object(
            {
                "accountId": None,
                "clientId": None,
                "status": None,
                "pid": None,
                "error": None,
                "outcomeUnknown": None,
                **target.data,
            },
            target.path,
        )
        error_value = target.value("error")
        error = _Object(error_value, f"{target.path}.error") if error_value is not None else None
        results.append(
            TargetResult(
                success=target.boolean("success"),
                status=target.string("status", nullable=True),
                account_id=target.string("accountId", nullable=True),
                client_id=target.string("clientId", nullable=True),
                pid=target.integer("pid", nullable=True),
                outcome_unknown=target.boolean("outcomeUnknown")
                if target.value("outcomeUnknown") is not None
                else None,
                error=ErrorInfo(code=error.text("code"), message=error.text("message"))
                if error is not None
                else None,
            )
        )
    return BatchResult(results)


def parse_ready(data: JsonObject) -> ReadyResult:
    ready = _Object(data, "data")
    return ReadyResult(
        status=ready.text("status"),
        account_id=ready.string("accountId", nullable=True),
        client_id=ready.text("clientId"),
        pid=ready.integer("pid", nullable=True),
    )


def parse_import(data: JsonObject) -> AccountImportResult:
    root = _Object(data, "data")
    failures = []
    for index, value in enumerate(root.array("failed")):
        failure = _Object(value, f"data.failed[{index}]")
        failures.append(ImportFailure(line=failure.count("line"), reason=failure.text("reason")))
    return AccountImportResult(root.count("imported"), root.count("updated"), failures)


def read_value(data: JsonObject) -> JsonValue:
    root = _Object(data, "data")
    root.text("key")
    return root.value("value")


def parse_settings(data: JsonObject) -> list[Setting]:
    settings = []
    for index, value in enumerate(_Object(data, "data").array("entries")):
        entry = _Object(value, f"data.entries[{index}]")
        settings.append(
            Setting(
                key=entry.text("key"),
                value=entry.value("value"),
                value_type=entry.text("valueType"),
                default=entry.value("default"),
                default_note=entry.string("defaultNote", nullable=True),
                description=entry.text("description"),
                allowed_values=entry.value("allowedValues"),
                minimum=entry.integer("minimum", nullable=True),
                maximum=entry.integer("maximum", nullable=True),
                relaunch_recommended=entry.boolean("relaunchRecommended"),
            )
        )
    return settings


def _string_list(root: _Object, key: str) -> list[str]:
    values = root.array(key)
    if any(not isinstance(value, str) for value in values):
        root._invalid(key, "an array of strings")
    return cast(list[str], values)


def parse_changes(data: JsonObject) -> SettingsChanges:
    root = _Object(data, "data")
    return SettingsChanges(
        changed_keys=_string_list(root, "changedKeys"),
        relaunch_recommended_keys=_string_list(root, "relaunchRecommendedKeys"),
        key=root.text("key") if "key" in data else None,
        value=root.value("value") if "key" in data else None,
        settings=root.object("settings").data if "settings" in data else None,
    )


def parse_export(data: JsonObject) -> ExportResult:
    root = _Object(data, "data")
    return ExportResult(
        path=Path(root.text("path")),
        secrets_redacted=root.boolean("secretsRedacted") if "secretsRedacted" in data else None,
    )
