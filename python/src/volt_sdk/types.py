"""Public snapshots returned by the Volt CLI.

IDs stay strings and timestamps stay Unix milliseconds. Status strings are
open-ended so an additive CLI release can introduce new values.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

JsonValue: TypeAlias = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class User:
    """Public Volt login identity, without tokens or profile attributes."""

    id: str
    username: str
    email: str
    role: str


@dataclass(frozen=True, slots=True)
class AuthState:
    """Login state; cached or offline data does not verify a session."""

    status: str
    user: User | None
    checked: bool


@dataclass(frozen=True, slots=True)
class ServiceInfo:
    """Public identity of the shared background service."""

    pid: int


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    """Service state, such as running, stopped, stopping, or unreachable."""

    state: str
    info: ServiceInfo | None


@dataclass(frozen=True, slots=True)
class VoltPaths:
    """Paths reported by the selected Volt installation."""

    data: Path
    workspace: Path
    scripts: Path
    autoexec: Path
    roblox_versions: Path


@dataclass(frozen=True, slots=True)
class Status:
    """Passive service and cached login status; unknown counts remain None."""

    version: str
    channel: str
    paths: VoltPaths
    service: ServiceStatus
    login: AuthState
    client_count: int | None


@dataclass(frozen=True, slots=True)
class AccountResourceUsage:
    """Resource sample associated with a saved account's tracked process."""

    pid: int
    memory_bytes: int
    memory_percent_of_machine: float | None
    cpu_percent_of_machine: float | None
    sampled_at_ms: int


@dataclass(frozen=True, slots=True)
class Account:
    """A saved Roblox account snapshot. Cookies are never included."""

    id: str
    user_id: str
    username: str
    display_name: str
    alias: str
    group: str
    notes: str
    cookie_status: str
    last_check_at_ms: int | None
    last_launch_at_ms: int | None
    auto_relaunch: bool
    assigned_private_server_id: str | None
    active_pid: int | None
    connection_status: str
    resource_usage: AccountResourceUsage | None
    created_at_ms: int
    updated_at_ms: int


@dataclass(frozen=True, slots=True)
class Client:
    """A client snapshot; Roblox identity can be unknown before connection."""

    id: str
    name: str
    state: str
    user_id: str | None
    username: str | None
    display_name: str | None


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """Public error for one target in a batch."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class TargetResult:
    """One target's outcome; sent confirms delivery, not script completion."""

    success: bool
    status: str | None = None
    account_id: str | None = None
    client_id: str | None = None
    pid: int | None = None
    error: ErrorInfo | None = None
    outcome_unknown: bool | None = None


@dataclass(frozen=True, slots=True)
class BatchResult:
    """All outcomes from an action, including an action on a single target."""

    results: list[TargetResult]

    @property
    def success(self) -> bool:
        """Whether every target succeeded."""
        return all(result.success for result in self.results)


@dataclass(frozen=True, slots=True)
class ReadyResult:
    """The connected client found by wait()."""

    status: str
    account_id: str | None
    client_id: str
    pid: int | None


@dataclass(frozen=True, slots=True)
class ImportFailure:
    """A cookie import failure identified by line, without echoing its contents."""

    line: int
    reason: str


@dataclass(frozen=True, slots=True)
class AccountImportResult:
    """Counts and per-line failures from a cookie import."""

    imported: int
    updated: int
    failed: list[ImportFailure]


@dataclass(frozen=True, slots=True)
class Setting:
    """A setting's current value and help supplied by the CLI."""

    key: str
    value: JsonValue
    value_type: str
    default: JsonValue
    default_note: str | None
    description: str
    allowed_values: JsonValue
    minimum: int | None
    maximum: int | None
    relaunch_recommended: bool


@dataclass(frozen=True, slots=True)
class SettingsChanges:
    """A settings patch/import/reset and its relaunch hints."""

    changed_keys: list[str]
    relaunch_recommended_keys: list[str]
    key: str | None = None
    value: JsonValue = None
    settings: JsonObject | None = None


@dataclass(frozen=True, slots=True)
class ExportResult:
    """A file written atomically by the CLI; redaction is None for settings."""

    path: Path
    secrets_redacted: bool | None = None


@dataclass(frozen=True, slots=True)
class Progress:
    """Public percentage; None means the amount of work is unknown."""

    percent: int | None


@dataclass(frozen=True, slots=True)
class LogEntry:
    """One complete script message, with its Unicode and newlines preserved."""

    type: str
    timestamp_ms: int
    client_id: str
    account_id: str | None
    severity: str
    content: str
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class SnapshotEvent:
    """Initial or refreshed public state from the event stream."""

    type: str
    timestamp_ms: int
    accounts: list[Account]
    clients: list[Client]
    settings: JsonObject
    configuration: JsonObject
    auth: AuthState


@dataclass(frozen=True, slots=True)
class Event:
    """A known change, refresh, truncation, or stopping notification."""

    type: str
    timestamp_ms: int
    client_id: str | None = None
    account_id: str | None = None
    auth: AuthState | None = None
    id: str | None = None
    phase: str | None = None
    progress: Progress | None = None


@dataclass(frozen=True, slots=True)
class UnknownEvent:
    """A future notification, retaining all of its public data."""

    type: str
    data: JsonObject
    timestamp_ms: int | None = None


StreamEvent: TypeAlias = LogEntry | SnapshotEvent | Event | UnknownEvent


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """A live installation sample or package-download percentage."""

    type: str
    percent: int | None
    id: str | None = None
    phase: str | None = None


AsyncProgressCallback: TypeAlias = Callable[[ProgressEvent], Awaitable[None] | None]


@dataclass(frozen=True, slots=True)
class FileStatus:
    file_name: str
    installed: bool
    version: str | None


@dataclass(frozen=True, slots=True)
class FilesStatus:
    installed: bool
    missing_files: list[str]
    file_statuses: list[FileStatus]


@dataclass(frozen=True, slots=True)
class RobloxInstallation:
    installed: bool
    path: Path | None
    version: str | None
    kind: str | None


@dataclass(frozen=True, slots=True)
class InstallationStatus:
    roblox: RobloxInstallation
    volt: FilesStatus


@dataclass(frozen=True, slots=True)
class UpdateCheck:
    """A common update check with target-specific public details as native JSON."""

    target: str
    update_available: bool
    details: JsonObject
    current_version: str | None = None
    version: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class RobloxStatus:
    roblox: RobloxInstallation
    supported: bool | None
    update: UpdateCheck | None
    check_error: ErrorInfo | None


@dataclass(frozen=True, slots=True)
class FileOutcome:
    file_name: str
    action: str
    version: str | None


@dataclass(frozen=True, slots=True)
class InstalledRoblox:
    path: Path
    version_hash: str
    client_version: str


@dataclass(frozen=True, slots=True)
class InstallationResult:
    changed: bool
    warnings: list[ErrorInfo]
    status: InstallationStatus | None = None
    status_error: ErrorInfo | None = None
    files: list[FileOutcome] | None = None
    roblox: InstalledRoblox | None = None
    pid: int | None = None


@dataclass(frozen=True, slots=True)
class Operation:
    """A recorded operation. Reading its status does not imply success."""

    id: str
    target: str
    phase: str
    action: str | None = None
    progress: Progress | None = None
    result: InstallationResult | None = None
    error: ErrorInfo | None = None
    current_version: str | None = None
    version: str | None = None
    rollback: str | None = None
    status_executable: Path | None = None

    @property
    def finished(self) -> bool:
        return self.phase in {"succeeded", "failed", "cancelled", "interrupted"}

    @property
    def success(self) -> bool:
        return self.phase == "succeeded"


@dataclass(frozen=True, slots=True)
class UpdateTargetResult:
    """One ordered target from update all, including dependent skips."""

    target: str
    success: bool
    status: str
    data: JsonValue
    operation: Operation | None = None
    check: UpdateCheck | None = None
    error: ErrorInfo | None = None
    message: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateBatchResult:
    results: list[UpdateTargetResult]

    @property
    def success(self) -> bool:
        return all(result.success for result in self.results)
