//! Version-one wire decoding. Keep CLI-specific shapes out of resource methods.
use crate::{
    ErrorInfo, ErrorKind, ErrorResult, Event, JsonObject, LogEntry, Operation, Progress,
    ProgressEvent, Result, RobloxStatus, ServiceStatus, SettingsChanges, StreamEvent, UnknownEvent,
    UpdateBatchResult, UpdateCheck, UpdateTargetResult, VoltError,
};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

pub(crate) fn decode<T: DeserializeOwned>(value: Value) -> Result<T> {
    T::deserialize(&value).map_err(|error| {
        let mut failure = VoltError::protocol(format!("Invalid public CLI data: {error}"));
        failure.data = value;
        failure
    })
}

fn log(value: Value) -> Result<LogEntry> {
    if value.get("type").and_then(Value::as_str) != Some("log") {
        let mut error = VoltError::protocol("Expected a log record with type 'log'");
        error.data = value;
        return Err(error);
    }
    decode(value)
}

pub(crate) fn logs(data: Value) -> Result<Vec<LogEntry>> {
    let entries = field(&data, "entries")?;
    match entries {
        Value::Array(entries) => entries.into_iter().map(log).collect(),
        other => {
            let mut error = VoltError::protocol("Expected an array at data.entries");
            error.data = other;
            Err(error)
        }
    }
}

pub(crate) fn field(value: &Value, key: &str) -> Result<Value> {
    value
        .as_object()
        .and_then(|v| v.get(key))
        .cloned()
        .ok_or_else(|| {
            let mut error = VoltError::protocol(format!("Expected field data.{key}"));
            error.data = value.clone();
            error
        })
}

pub(crate) fn kind(code: &str, exit: Option<i32>) -> ErrorKind {
    match code {
        "LOGIN_REQUIRED" | "SESSION_EXPIRED" => ErrorKind::Authentication,
        "ACCOUNT_NOT_FOUND" | "CLIENT_NOT_FOUND" | "CLIENT_NOT_READY" | "NO_TARGETS" => {
            ErrorKind::Target
        }
        "TIMEOUT" => ErrorKind::Timeout,
        "PARTIAL_FAILURE" => ErrorKind::PartialFailure,
        "CANCELLED" => ErrorKind::Cancelled,
        _ => match exit {
            Some(3) => ErrorKind::Authentication,
            Some(4) => ErrorKind::Target,
            Some(5) => ErrorKind::Timeout,
            Some(6) => ErrorKind::PartialFailure,
            Some(130) => ErrorKind::Cancelled,
            _ => ErrorKind::Other,
        },
    }
}

pub(crate) fn envelope(
    bytes: &[u8],
    exit: Option<i32>,
    stderr: &str,
    streaming: bool,
) -> Result<Value> {
    let parsed = serde_json::from_slice::<Value>(bytes);
    let result = match parsed {
        Err(_) if !streaming && exit != Some(0) => Err(VoltError::new(
            ErrorKind::CliExecution,
            "CLI_EXITED",
            "Volt exited without a valid JSON result",
        )),
        Err(_) => Err(VoltError::protocol(
            "Volt did not return one valid UTF-8 JSON result",
        )),
        Ok(value) => parse_envelope(&value, exit, streaming).map_err(|mut error| {
            if error.kind == ErrorKind::Protocol {
                error.data = value;
            }
            error
        }),
    };
    result.map_err(|mut error| {
        error.exit_code = if streaming { None } else { exit };
        error.stderr = stderr.into();
        error
    })
}

fn parse_envelope(value: &Value, exit: Option<i32>, streaming: bool) -> Result<Value> {
    let version: i64 = decode(field(value, "schemaVersion")?)?;
    if version != 1 {
        return Err(VoltError::new(
            ErrorKind::Protocol,
            "UNSUPPORTED_SCHEMA",
            "This SDK supports CLI schema version 1",
        ));
    }
    let ok: bool = decode(field(value, "ok")?)?;
    let data = field(value, "data")?;
    let error = field(value, "error")?;
    if ok {
        if (!streaming && exit != Some(0)) || !error.is_null() || !data.is_object() {
            return Err(VoltError::protocol(
                "Volt's success result conflicts with its data, error, or exit code",
            ));
        }
        return Ok(data);
    }
    if !streaming && exit == Some(0) {
        return Err(VoltError::protocol(
            "Volt returned an error result with a successful exit code",
        ));
    }
    let detail: ErrorInfo = decode(error)?;
    let mut failure = VoltError::new(kind(&detail.code, exit), detail.code, detail.message);
    failure.result = error_result(&data).map(Box::new);
    failure.data = data;
    Err(failure)
}

pub(crate) fn error_result(data: &Value) -> Option<ErrorResult> {
    if let Some(value) = data.get("operation") {
        operation(value.clone())
            .ok()
            .map(|v| ErrorResult::Operation(Box::new(v)))
    } else if let Some(rows) = data.get("results") {
        if rows
            .as_array()
            .is_some_and(|rows| rows.iter().any(|row| row.get("target").is_some()))
        {
            update_batch(data.clone()).ok().map(ErrorResult::Updates)
        } else {
            decode(data.clone()).ok().map(ErrorResult::Batch)
        }
    } else if ["imported", "updated", "failed"]
        .iter()
        .all(|key| data.get(key).is_some())
    {
        decode(data.clone()).ok().map(ErrorResult::AccountImport)
    } else if ["status", "user", "checked"]
        .iter()
        .all(|key| data.get(key).is_some())
    {
        decode(data.clone()).ok().map(ErrorResult::Auth)
    } else {
        None
    }
}

pub(crate) fn service(data: Value) -> Result<ServiceStatus> {
    decode(json!({"state": field(&data, "state")?, "info": field(&data, "service")?}))
}

pub(crate) fn check(value: Value) -> Result<UpdateCheck> {
    let target: String = decode(field(&value, "target")?)?;
    let details = if target == "app" {
        value.clone()
    } else {
        field(&value, "details")?
    };
    let current_key = if target == "app" {
        "currentVersion"
    } else {
        "currentClientVersion"
    };
    let version_key = if target == "app" {
        "version"
    } else {
        "latestVersionHash"
    };
    Ok(UpdateCheck {
        target,
        update_available: decode(field(&details, "updateAvailable")?)?,
        current_version: optional(&details, current_key)?,
        version: optional(&details, version_key)?,
        notes: optional(&details, "notes")?,
        details: decode(details)?,
    })
}

fn optional<T: DeserializeOwned>(value: &Value, key: &str) -> Result<Option<T>> {
    match value.get(key) {
        Some(value) => decode(value.clone()),
        None => Ok(None),
    }
}

pub(crate) fn operation(mut value: Value) -> Result<Operation> {
    let target: String = decode(field(&value, "target")?)?;
    if target == "app" {
        let message: Option<String> = optional(&value, "error")?;
        value["error"] = match message {
            Some(message) => {
                json!({"code": optional::<String>(&value, "errorCode")?.unwrap_or_else(|| "UPDATE_FAILED".into()), "message": message})
            }
            None => Value::Null,
        };
    }
    let result: Operation = decode(value)?;
    if result
        .status_executable
        .as_ref()
        .is_some_and(|path| !path.is_absolute())
    {
        return Err(VoltError::protocol(
            "statusExecutable must be an absolute executable path",
        ));
    }
    Ok(result)
}

pub(crate) fn update_batch(data: Value) -> Result<UpdateBatchResult> {
    let rows: Vec<Value> = decode(field(&data, "results")?)?;
    let mut results = Vec::new();
    for row in rows {
        let nested = row.get("data").cloned().unwrap_or(Value::Null);
        if !nested.is_null() && !nested.is_object() {
            return Err(VoltError::protocol(
                "Expected update target data to be an object or null",
            ));
        }
        results.push(UpdateTargetResult {
            target: decode(field(&row, "target")?)?,
            success: decode(field(&row, "success")?)?,
            status: decode(field(&row, "status")?)?,
            operation: nested
                .get("operation")
                .map(|value| operation(value.clone()))
                .transpose()?,
            check: nested
                .get("check")
                .map(|value| check(value.clone()))
                .transpose()?,
            error: optional(&row, "error")?,
            message: optional(&row, "message")?,
            data: nested,
        });
    }
    Ok(UpdateBatchResult { results })
}

pub(crate) fn roblox(data: Value) -> Result<RobloxStatus> {
    let update = field(&data, "update")?;
    Ok(RobloxStatus {
        roblox: decode(field(&data, "roblox")?)?,
        supported: decode(field(&data, "supported")?)?,
        update: if update.is_null() {
            None
        } else {
            Some(check(update)?)
        },
        check_error: decode(field(&data, "checkError")?)?,
    })
}

pub(crate) fn changes(data: Value) -> Result<SettingsChanges> {
    if data.get("key").is_some() {
        let _: String = decode(field(&data, "key")?)?;
        let _ = field(&data, "value")?;
    }
    if let Some(settings) = data.get("settings") {
        let _: JsonObject = decode(settings.clone())?;
    }
    decode(data)
}

pub(crate) fn progress(bytes: &[u8]) -> Result<Option<ProgressEvent>> {
    let Ok(value) = serde_json::from_slice::<Value>(bytes) else {
        return Ok(None);
    };
    let Some(kind) = value.get("type").and_then(Value::as_str) else {
        return Ok(None);
    };
    if !matches!(kind, "installation_progress" | "package_progress") {
        return Ok(None);
    }
    if decode::<i64>(field(&value, "schemaVersion")?)? != 1 {
        return Err(VoltError::new(
            ErrorKind::Protocol,
            "UNSUPPORTED_SCHEMA",
            "Unsupported installation progress schema",
        ));
    }
    let (id, phase, percent) = if kind == "installation_progress" {
        let sample: Option<Progress> = decode(field(&value, "progress")?)?;
        (
            Some(decode(field(&value, "id")?)?),
            Some(decode(field(&value, "phase")?)?),
            sample.and_then(|v| v.percent),
        )
    } else {
        (None, None, decode::<Progress>(value.clone())?.percent)
    };
    Ok(Some(ProgressEvent {
        kind: kind.into(),
        percent,
        id,
        phase,
    }))
}

pub(crate) fn event(data: Value) -> Result<StreamEvent> {
    let kind: String = decode(field(&data, "type")?)?;
    match kind.as_str() {
        "log" => Ok(StreamEvent::Log(log(data)?)),
        "snapshot" => Ok(StreamEvent::Snapshot(Box::new(decode(data)?))),
        "clients_changed"
        | "accounts_changed"
        | "settings_changed"
        | "auth_changed"
        | "logs_changed"
        | "logs_cleared"
        | "logs_truncated"
        | "installation_changed"
        | "updates_changed"
        | "refresh"
        | "stopping" => Ok(StreamEvent::Event(Event {
            kind: kind.clone(),
            timestamp_ms: decode(field(&data, "timestampMs")?)?,
            client_id: optional(&data, "clientId")?,
            account_id: optional(&data, "accountId")?,
            auth: if kind == "auth_changed" {
                Some(decode(field(&data, "auth")?)?)
            } else {
                None
            },
            id: if kind == "installation_changed" {
                Some(decode(field(&data, "id")?)?)
            } else {
                None
            },
            phase: if kind == "installation_changed" {
                Some(decode(field(&data, "phase")?)?)
            } else {
                None
            },
            progress: if kind == "installation_changed" {
                decode(field(&data, "progress")?)?
            } else {
                None
            },
        })),
        _ => Ok(StreamEvent::Unknown(UnknownEvent {
            kind,
            timestamp_ms: data.get("timestampMs").and_then(Value::as_i64),
            data: decode(data)?,
        })),
    }
}
