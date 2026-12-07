"""Decode the CLI's public installation, update, and progress results."""

from __future__ import annotations

import json
from pathlib import Path

from ._protocol import _invalid_constant, _Object, _string_list
from .errors import ProtocolError
from .types import (
    ErrorInfo,
    FileOutcome,
    FilesStatus,
    FileStatus,
    InstallationResult,
    InstallationStatus,
    InstalledRoblox,
    JsonObject,
    JsonValue,
    Operation,
    Progress,
    ProgressEvent,
    RobloxInstallation,
    RobloxStatus,
    ServiceInfo,
    ServiceStatus,
    UpdateBatchResult,
    UpdateCheck,
    UpdateTargetResult,
)


def _text(root: _Object, key: str) -> str | None:
    return root.string(key, nullable=True) if key in root.data else None


def parse_error(value: JsonValue, path: str) -> ErrorInfo | None:
    if value is None:
        return None
    error = _Object(value, path)
    return ErrorInfo(error.text("code"), error.text("message"))


def parse_progress_value(value: JsonValue, path: str) -> Progress | None:
    if value is None:
        return None
    root = _Object(value, path)
    percent = root.integer("percent", nullable=True)
    if percent is not None and not 0 <= percent <= 100:
        root._invalid("percent", "a percentage from 0 to 100 or null")
    return Progress(percent)


def parse_progress(line: bytes) -> ProgressEvent | None:
    try:
        data = json.loads(line.decode("utf-8"), parse_constant=_invalid_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None  # Ordinary diagnostics remain stderr, not progress records.
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("type"), str)
        or data.get("type") not in {"installation_progress", "package_progress"}
    ):
        return None
    root = _Object(data, "progress")
    if root.count("schemaVersion") != 1:
        raise ProtocolError(
            "Unsupported installation progress schema.", code="UNSUPPORTED_SCHEMA", data=data
        )
    if root.text("type") == "package_progress":
        sample = parse_progress_value(data, "progress")
        assert sample is not None
        return ProgressEvent("package_progress", sample.percent)
    sample = parse_progress_value(root.value("progress"), "progress.progress")
    return ProgressEvent(
        type="installation_progress",
        id=root.text("id"),
        phase=root.text("phase"),
        percent=sample.percent if sample is not None else None,
    )


def parse_roblox_installation(value: JsonValue, path: str) -> RobloxInstallation:
    root = _Object(value, path)
    location = root.string("path", nullable=True)
    return RobloxInstallation(
        installed=root.boolean("installed"),
        path=Path(location) if location is not None else None,
        version=root.string("version", nullable=True),
        kind=root.string("kind", nullable=True),
    )


def parse_installation(value: JsonValue, path: str = "data.installation") -> InstallationStatus:
    root = _Object(value, path)
    volt = root.object("volt")
    files = []
    for index, value in enumerate(volt.array("fileStatuses")):
        file = _Object(value, f"{volt.path}.fileStatuses[{index}]")
        files.append(
            FileStatus(
                file.text("fileName"),
                file.boolean("installed"),
                file.string("version", nullable=True),
            )
        )
    return InstallationStatus(
        roblox=parse_roblox_installation(root.value("roblox"), f"{path}.roblox"),
        volt=FilesStatus(volt.boolean("installed"), _string_list(volt, "missingFiles"), files),
    )


def parse_check(value: JsonValue, path: str = "data.check") -> UpdateCheck:
    root = _Object(value, path)
    target = root.text("target")
    details = root if target == "app" else root.object("details")
    return UpdateCheck(
        target=target,
        update_available=details.boolean("updateAvailable"),
        details=details.data,
        current_version=_text(
            details, "currentVersion" if target == "app" else "currentClientVersion"
        ),
        version=_text(details, "version" if target == "app" else "latestVersionHash"),
        notes=_text(details, "notes"),
    )


def parse_roblox_status(data: JsonObject) -> RobloxStatus:
    root = _Object(data, "data")
    supported = root.value("supported")
    if supported is not None:
        supported = root.boolean("supported")
    return RobloxStatus(
        roblox=parse_roblox_installation(root.value("roblox"), "data.roblox"),
        supported=supported,
        update=parse_check(root.value("update"), "data.update")
        if root.value("update") is not None
        else None,
        check_error=parse_error(root.value("checkError"), "data.checkError"),
    )


def _installation_result(value: JsonValue, path: str) -> InstallationResult:
    root = _Object(value, path)
    warnings = []
    for index, value in enumerate(root.array("warnings") if "warnings" in root.data else []):
        warning = parse_error(value, f"{path}.warnings[{index}]")
        if warning is None:
            root._invalid("warnings", "an array of error objects")
        assert warning is not None
        warnings.append(warning)
    files = None
    if "files" in root.data and root.value("files") is not None:
        files = []
        for index, value in enumerate(root.array("files")):
            file = _Object(value, f"{path}.files[{index}]")
            files.append(
                FileOutcome(
                    file.text("fileName"),
                    file.text("action"),
                    file.string("version", nullable=True),
                )
            )
    roblox = None
    if "roblox" in root.data and root.value("roblox") is not None:
        installed = root.object("roblox")
        roblox = InstalledRoblox(
            Path(installed.text("path")),
            installed.text("versionHash"),
            installed.text("clientVersion"),
        )
    return InstallationResult(
        changed=root.boolean("changed"),
        warnings=warnings,
        files=files,
        roblox=roblox,
        status=parse_installation(root.value("status"), f"{path}.status")
        if root.data.get("status") is not None
        else None,
        status_error=parse_error(root.data.get("statusError"), f"{path}.statusError"),
        pid=root.integer("pid", nullable=True) if "pid" in root.data else None,
    )


def parse_operation(value: JsonValue, path: str = "data.operation") -> Operation:
    root = _Object(value, path)
    target = root.text("target")
    helper = _text(root, "statusExecutable")
    helper_path = Path(helper) if helper is not None else None
    if helper_path is not None and not helper_path.is_absolute():
        root._invalid("statusExecutable", "an absolute executable path")
    if target == "app":
        message = _text(root, "error")
        error = (
            ErrorInfo(_text(root, "errorCode") or "UPDATE_FAILED", message)
            if message is not None
            else None
        )
    else:
        error = parse_error(root.data.get("error"), f"{path}.error")
    return Operation(
        id=root.text("id"),
        target=target,
        phase=root.text("phase"),
        action=_text(root, "action"),
        progress=parse_progress_value(root.data.get("progress"), f"{path}.progress"),
        result=_installation_result(root.value("result"), f"{path}.result")
        if root.data.get("result") is not None
        else None,
        error=error,
        current_version=_text(root, "currentVersion"),
        version=_text(root, "version"),
        rollback=_text(root, "rollback"),
        status_executable=helper_path,
    )


def parse_update_batch(data: JsonObject) -> UpdateBatchResult:
    outcomes = []
    for index, value in enumerate(_Object(data, "data").array("results")):
        root = _Object(value, f"data.results[{index}]")
        nested = root.data.get("data")
        details = _Object(nested, f"{root.path}.data") if nested is not None else None
        outcomes.append(
            UpdateTargetResult(
                target=root.text("target"),
                success=root.boolean("success"),
                status=root.text("status"),
                data=nested,
                message=_text(root, "message"),
                error=parse_error(root.data.get("error"), f"{root.path}.error"),
                operation=parse_operation(details.value("operation"), f"{details.path}.operation")
                if details is not None and "operation" in details.data
                else None,
                check=parse_check(details.value("check"), f"{details.path}.check")
                if details is not None and "check" in details.data
                else None,
            )
        )
    return UpdateBatchResult(outcomes)


def parse_service(data: JsonObject) -> ServiceStatus:
    root = _Object(data, "data")
    service = root.value("service")
    return ServiceStatus(
        root.text("state"),
        ServiceInfo(_Object(service, "data.service").count("pid")) if service is not None else None,
    )
