//! Typed public snapshots. IDs and status strings retain their CLI values.

use serde::{Deserialize, Deserializer, Serialize};
use std::{path::PathBuf, time::Duration};

pub type JsonValue = serde_json::Value;
pub type JsonObject = serde_json::Map<String, JsonValue>;

// A required nullable field must not silently become None when absent.
fn required_nullable<'de, D, T>(deserializer: D) -> std::result::Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(deserializer)
}
fn required_percent<'de, D>(deserializer: D) -> std::result::Result<Option<i64>, D::Error>
where
    D: Deserializer<'de>,
{
    let percent = Option::<i64>::deserialize(deserializer)?;
    if percent.is_some_and(|v| !(0..=100).contains(&v)) {
        return Err(serde::de::Error::custom(
            "percentage must be between 0 and 100",
        ));
    }
    Ok(percent)
}

/// Public Volt login identity, without tokens or profile attributes.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct User {
    pub id: String,
    pub username: String,
    pub email: String,
    pub role: String,
}

/// Login state; cached or offline data does not verify a session.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AuthState {
    pub status: String,
    #[serde(deserialize_with = "required_nullable")]
    pub user: Option<User>,
    pub checked: bool,
}

/// Public identity of the shared background service.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceInfo {
    pub pid: i64,
}

/// Service state, such as running, stopped, stopping, or unreachable.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceStatus {
    pub state: String,
    #[serde(deserialize_with = "required_nullable")]
    pub info: Option<ServiceInfo>,
}

/// Paths reported by the selected Volt installation.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct VoltPaths {
    pub data: PathBuf,
    pub workspace: PathBuf,
    pub scripts: PathBuf,
    pub autoexec: PathBuf,
    pub roblox_versions: PathBuf,
}

/// Passive service and cached login status; unknown counts remain None.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    pub version: String,
    pub channel: String,
    pub paths: VoltPaths,
    pub service: ServiceStatus,
    pub login: AuthState,
    #[serde(deserialize_with = "required_nullable")]
    pub client_count: Option<i64>,
}

/// Resource sample associated with a saved account's tracked process.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AccountResourceUsage {
    pub pid: i64,
    pub memory_bytes: i64,
    #[serde(deserialize_with = "required_nullable")]
    pub memory_percent_of_machine: Option<f64>,
    #[serde(deserialize_with = "required_nullable")]
    pub cpu_percent_of_machine: Option<f64>,
    pub sampled_at_ms: i64,
}

/// A saved Roblox account snapshot. Cookies are never included.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Account {
    pub id: String,
    pub user_id: String,
    pub username: String,
    pub display_name: String,
    pub alias: String,
    pub group: String,
    pub notes: String,
    pub cookie_status: String,
    #[serde(deserialize_with = "required_nullable")]
    pub last_check_at_ms: Option<i64>,
    #[serde(deserialize_with = "required_nullable")]
    pub last_launch_at_ms: Option<i64>,
    pub auto_relaunch: bool,
    #[serde(deserialize_with = "required_nullable")]
    pub assigned_private_server_id: Option<String>,
    #[serde(deserialize_with = "required_nullable")]
    pub active_pid: Option<i64>,
    pub connection_status: String,
    #[serde(deserialize_with = "required_nullable")]
    pub resource_usage: Option<AccountResourceUsage>,
    pub created_at_ms: i64,
    pub updated_at_ms: i64,
}

/// A client snapshot; Roblox identity can be unknown before connection.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Client {
    pub id: String,
    pub name: String,
    pub state: String,
    #[serde(deserialize_with = "required_nullable")]
    pub user_id: Option<String>,
    #[serde(deserialize_with = "required_nullable")]
    pub username: Option<String>,
    #[serde(deserialize_with = "required_nullable")]
    pub display_name: Option<String>,
}

/// Public error for one target in a batch.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ErrorInfo {
    pub code: String,
    pub message: String,
}

/// One target's outcome; sent confirms delivery, not script completion.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TargetResult {
    pub success: bool,
    #[serde(default)]
    pub status: Option<String>,
    #[serde(default)]
    pub account_id: Option<String>,
    #[serde(default)]
    pub client_id: Option<String>,
    #[serde(default)]
    pub pid: Option<i64>,
    #[serde(default)]
    pub error: Option<ErrorInfo>,
    #[serde(default)]
    pub outcome_unknown: Option<bool>,
}

/// All outcomes from an action, including an action on a single target.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BatchResult {
    pub results: Vec<TargetResult>,
}

/// The connected client found by wait().
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReadyResult {
    pub status: String,
    #[serde(deserialize_with = "required_nullable")]
    pub account_id: Option<String>,
    pub client_id: String,
    #[serde(deserialize_with = "required_nullable")]
    pub pid: Option<i64>,
}

/// A cookie import failure identified by line, without echoing its contents.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ImportFailure {
    pub line: i64,
    pub reason: String,
}

/// Counts and per-line failures from a cookie import.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AccountImportResult {
    pub imported: i64,
    pub updated: i64,
    pub failed: Vec<ImportFailure>,
}

/// A setting's current value and help supplied by the CLI.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Setting {
    pub key: String,
    pub value: JsonValue,
    pub value_type: String,
    pub default: JsonValue,
    #[serde(deserialize_with = "required_nullable")]
    pub default_note: Option<String>,
    pub description: String,
    pub allowed_values: JsonValue,
    #[serde(deserialize_with = "required_nullable")]
    pub minimum: Option<i64>,
    #[serde(deserialize_with = "required_nullable")]
    pub maximum: Option<i64>,
    pub relaunch_recommended: bool,
}

/// A settings patch/import/reset and its relaunch hints.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SettingsChanges {
    pub changed_keys: Vec<String>,
    pub relaunch_recommended_keys: Vec<String>,
    #[serde(default)]
    pub key: Option<String>,
    #[serde(default)]
    pub value: JsonValue,
    #[serde(default)]
    pub settings: Option<JsonObject>,
}

/// A file written atomically by the CLI; redaction is None for settings.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ExportResult {
    pub path: PathBuf,
    #[serde(default)]
    pub secrets_redacted: Option<bool>,
}

/// Public percentage; None means the amount of work is unknown.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Progress {
    #[serde(deserialize_with = "required_percent")]
    pub percent: Option<i64>,
}

/// One complete script message, with its Unicode and newlines preserved.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LogEntry {
    #[serde(rename = "type")]
    pub kind: String,
    pub timestamp_ms: i64,
    pub client_id: String,
    #[serde(deserialize_with = "required_nullable")]
    pub account_id: Option<String>,
    pub severity: String,
    pub content: String,
    #[serde(default)]
    pub truncated: bool,
}

/// Initial or refreshed public state from the event stream.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SnapshotEvent {
    #[serde(rename = "type")]
    pub kind: String,
    pub timestamp_ms: i64,
    pub accounts: Vec<Account>,
    pub clients: Vec<Client>,
    pub settings: JsonObject,
    pub configuration: JsonObject,
    pub auth: AuthState,
}

/// A known change, refresh, truncation, or stopping notification.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Event {
    #[serde(rename = "type")]
    pub kind: String,
    pub timestamp_ms: i64,
    #[serde(default)]
    pub client_id: Option<String>,
    #[serde(default)]
    pub account_id: Option<String>,
    #[serde(default)]
    pub auth: Option<AuthState>,
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub phase: Option<String>,
    #[serde(default)]
    pub progress: Option<Progress>,
}

/// A future notification, retaining all of its public data.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UnknownEvent {
    #[serde(rename = "type")]
    pub kind: String,
    pub data: JsonObject,
    #[serde(default)]
    pub timestamp_ms: Option<i64>,
}

/// A live installation sample or package-download percentage.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProgressEvent {
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(deserialize_with = "required_percent")]
    pub percent: Option<i64>,
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub phase: Option<String>,
}

/// Public FileStatus snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FileStatus {
    pub file_name: String,
    pub installed: bool,
    #[serde(deserialize_with = "required_nullable")]
    pub version: Option<String>,
}

/// Public FilesStatus snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FilesStatus {
    pub installed: bool,
    pub missing_files: Vec<String>,
    pub file_statuses: Vec<FileStatus>,
}

/// Public RobloxInstallation snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RobloxInstallation {
    pub installed: bool,
    #[serde(deserialize_with = "required_nullable")]
    pub path: Option<PathBuf>,
    #[serde(deserialize_with = "required_nullable")]
    pub version: Option<String>,
    #[serde(deserialize_with = "required_nullable")]
    pub kind: Option<String>,
}

/// Public InstallationStatus snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InstallationStatus {
    pub roblox: RobloxInstallation,
    pub volt: FilesStatus,
}

/// A common update check with target-specific public details as native JSON.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateCheck {
    pub target: String,
    pub update_available: bool,
    pub details: JsonObject,
    #[serde(default)]
    pub current_version: Option<String>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub notes: Option<String>,
}

/// Public RobloxStatus snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RobloxStatus {
    pub roblox: RobloxInstallation,
    #[serde(deserialize_with = "required_nullable")]
    pub supported: Option<bool>,
    #[serde(deserialize_with = "required_nullable")]
    pub update: Option<UpdateCheck>,
    #[serde(deserialize_with = "required_nullable")]
    pub check_error: Option<ErrorInfo>,
}

/// Public FileOutcome snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FileOutcome {
    pub file_name: String,
    pub action: String,
    #[serde(deserialize_with = "required_nullable")]
    pub version: Option<String>,
}

/// Public InstalledRoblox snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InstalledRoblox {
    pub path: PathBuf,
    pub version_hash: String,
    pub client_version: String,
}

/// Public InstallationResult snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InstallationResult {
    pub changed: bool,
    #[serde(default)]
    pub warnings: Vec<ErrorInfo>,
    #[serde(default)]
    pub status: Option<InstallationStatus>,
    #[serde(default)]
    pub status_error: Option<ErrorInfo>,
    #[serde(default)]
    pub files: Option<Vec<FileOutcome>>,
    #[serde(default)]
    pub roblox: Option<InstalledRoblox>,
    #[serde(default)]
    pub pid: Option<i64>,
}

/// A recorded operation. Reading its status does not imply success.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Operation {
    pub id: String,
    pub target: String,
    pub phase: String,
    #[serde(default)]
    pub action: Option<String>,
    #[serde(default)]
    pub progress: Option<Progress>,
    #[serde(default)]
    pub result: Option<InstallationResult>,
    #[serde(default)]
    pub error: Option<ErrorInfo>,
    #[serde(default)]
    pub current_version: Option<String>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub rollback: Option<String>,
    #[serde(default)]
    pub status_executable: Option<PathBuf>,
}

/// One ordered target from update all, including dependent skips.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateTargetResult {
    pub target: String,
    pub success: bool,
    pub status: String,
    pub data: JsonValue,
    #[serde(default)]
    pub operation: Option<Operation>,
    #[serde(default)]
    pub check: Option<UpdateCheck>,
    #[serde(default)]
    pub error: Option<ErrorInfo>,
    #[serde(default)]
    pub message: Option<String>,
}

/// Public UpdateBatchResult snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateBatchResult {
    pub results: Vec<UpdateTargetResult>,
}

impl BatchResult {
    pub fn success(&self) -> bool {
        self.results.iter().all(|result| result.success)
    }
}
impl UpdateBatchResult {
    pub fn success(&self) -> bool {
        self.results.iter().all(|result| result.success)
    }
}
impl Operation {
    pub fn finished(&self) -> bool {
        matches!(
            self.phase.as_str(),
            "succeeded" | "failed" | "cancelled" | "interrupted"
        )
    }
    pub fn success(&self) -> bool {
        self.phase == "succeeded"
    }
}
/// One notification, including future event kinds with their complete payload.
#[derive(Clone, Debug, PartialEq)]
#[non_exhaustive]
pub enum StreamEvent {
    Log(LogEntry),
    Snapshot(Box<SnapshotEvent>),
    Event(Event),
    Unknown(UnknownEvent),
}
/// A single check, or the ordered results of checking all update targets.
#[derive(Clone, Debug, PartialEq)]
pub enum UpdateCheckResult {
    Single(UpdateCheck),
    All(UpdateBatchResult),
}
/// Installation handoff, already-current check, or ordered update-all results.
#[derive(Clone, Debug, PartialEq)]
pub enum UpdateResult {
    Operation(Box<Operation>),
    UpToDate(UpdateCheck),
    All(UpdateBatchResult),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UpdateTarget {
    App,
    Files,
    Roblox,
    All,
}
impl UpdateTarget {
    pub(crate) fn arguments(self) -> Vec<String> {
        match self {
            Self::App => vec![],
            Self::Files => vec!["files".into()],
            Self::Roblox => vec!["roblox".into()],
            Self::All => vec!["all".into()],
        }
    }
}
/// Optional launch overrides; saved defaults are not changed.
#[derive(Clone, Debug, Default)]
pub struct LaunchOptions {
    pub place_id: Option<String>,
    pub private_server: Option<String>,
    pub wait: bool,
}
/// Number of complete retained messages; accepted range is 0 through 10000.
#[derive(Clone, Copy, Debug)]
pub struct LogOptions {
    pub tail: u16,
}
impl Default for LogOptions {
    fn default() -> Self {
        Self { tail: 100 }
    }
}
/// Explicitly include private-server links and codes in configuration output.
#[derive(Clone, Copy, Debug, Default)]
pub struct ConfigOptions {
    pub include_secrets: bool,
}
/// Polling deadline is separate from each CLI request's timeout.
#[derive(Clone, Copy, Debug)]
pub struct WaitOptions {
    pub timeout: Option<Duration>,
    pub poll_interval: Duration,
}
impl Default for WaitOptions {
    fn default() -> Self {
        Self {
            timeout: Some(Duration::from_secs(600)),
            poll_interval: Duration::from_millis(500),
        }
    }
}
/// An operation ID or a saved snapshot that retains its update helper path.
#[derive(Clone, Debug)]
pub enum OperationRef {
    Id(String),
    Snapshot(Box<Operation>),
}
impl From<&str> for OperationRef {
    fn from(value: &str) -> Self {
        Self::Id(value.into())
    }
}
impl From<String> for OperationRef {
    fn from(value: String) -> Self {
        Self::Id(value)
    }
}
impl From<&Operation> for OperationRef {
    fn from(value: &Operation) -> Self {
        Self::Snapshot(Box::new(value.clone()))
    }
}
impl From<Operation> for OperationRef {
    fn from(value: Operation) -> Self {
        Self::Snapshot(Box::new(value))
    }
}
