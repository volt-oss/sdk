use crate::{AccountImportResult, AuthState, BatchResult, Operation, UpdateBatchResult};
use serde_json::Value;
use std::fmt;

/// Category of a local SDK failure or public CLI error.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[non_exhaustive]
pub enum ErrorKind {
    CliNotFound,
    CliExecution,
    Protocol,
    Authentication,
    Target,
    Timeout,
    PartialFailure,
    Cancelled,
    InvalidArgument,
    Closed,
    Other,
}

/// Known state retained by a failed command, alongside its original JSON data.
#[derive(Clone, Debug, PartialEq)]
#[non_exhaustive]
pub enum ErrorResult {
    Auth(AuthState),
    Batch(BatchResult),
    AccountImport(AccountImportResult),
    Operation(Box<Operation>),
    Updates(UpdateBatchResult),
}

/// Structured failure. Display includes only the public message, not stderr.
#[derive(Clone, Debug, PartialEq)]
pub struct VoltError {
    pub kind: ErrorKind,
    pub code: String,
    pub message: String,
    pub data: Value,
    pub result: Option<Box<ErrorResult>>,
    pub exit_code: Option<i32>,
    pub stderr: Box<str>,
}

pub type Result<T> = std::result::Result<T, VoltError>;

impl VoltError {
    pub fn new(kind: ErrorKind, code: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            kind,
            code: code.into(),
            message: message.into(),
            data: Value::Null,
            result: None,
            exit_code: None,
            stderr: "".into(),
        }
    }

    pub(crate) fn invalid(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::InvalidArgument, "INVALID_ARGUMENT", message)
    }

    pub(crate) fn protocol(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Protocol, "INVALID_RESPONSE", message)
    }

    pub(crate) fn io(error: impl fmt::Display) -> Self {
        Self::new(
            ErrorKind::CliExecution,
            "CLI_IO_FAILED",
            format!("Volt CLI I/O failed: {error}"),
        )
    }
}

impl fmt::Display for VoltError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for VoltError {}
