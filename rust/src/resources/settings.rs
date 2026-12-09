use crate::{
    Document, ExportResult, JsonObject, JsonValue, Result, Setting, SettingsChanges, Volt,
    arguments::{self, command},
    protocol,
};
use std::path::Path;

/// Shared settings; names, defaults, validation, and relaunch hints come from the CLI.
pub struct Settings<'a>(pub(crate) &'a Volt);
impl Settings<'_> {
    /// List setting values and CLI-supplied help, defaults, and limits.
    pub async fn list(&self) -> Result<Vec<Setting>> {
        protocol::decode(protocol::field(
            &self.0.request(command(&["settings"]), None).await?,
            "entries",
        )?)
    }
    /// Read a native JSON value by its exact setting name.
    pub async fn get(&self, key: &str) -> Result<JsonValue> {
        arguments::id(key)?;
        let data = self
            .0
            .request(command(&["settings", "get", "--", key]), None)
            .await?;
        let _: String = protocol::decode(protocol::field(&data, "key")?)?;
        protocol::field(&data, "value")
    }
    /// Patch one key without replacing unrelated settings.
    pub async fn set(&self, key: &str, value: JsonValue) -> Result<SettingsChanges> {
        arguments::id(key)?;
        protocol::changes(
            self.0
                .request(
                    command(&["settings", "set", "--", key, &value.to_string()]),
                    None,
                )
                .await?,
        )
    }
    /// Import an object or UTF-8 text through stdin. Stale writes are not retried.
    pub async fn import_data(&self, document: impl Into<Document>) -> Result<SettingsChanges> {
        protocol::changes(
            self.0
                .request(
                    command(&["settings", "import", "--stdin"]),
                    Some(document.into().input()?),
                )
                .await?,
        )
    }
    /// Let the CLI capture the revision before reading a settings file.
    pub async fn import_file(&self, path: impl AsRef<Path>) -> Result<SettingsChanges> {
        protocol::changes(
            self.0
                .request(
                    vec![
                        "settings".into(),
                        "import".into(),
                        format!("--file={}", arguments::path(path.as_ref())?),
                    ],
                    None,
                )
                .await?,
        )
    }
    /// Export a plain settings document suitable for importing again.
    pub async fn export(&self) -> Result<JsonObject> {
        protocol::decode(protocol::field(
            &self
                .0
                .request(command(&["settings", "export"]), None)
                .await?,
            "settings",
        )?)
    }
    /// Let the CLI write the settings document atomically.
    pub async fn export_file(&self, path: impl AsRef<Path>) -> Result<ExportResult> {
        protocol::decode(
            self.0
                .request(
                    vec![
                        "settings".into(),
                        "export".into(),
                        format!("--file={}", arguments::path(path.as_ref())?),
                    ],
                    None,
                )
                .await?,
        )
    }
    /// Passing `true` explicitly supplies the CLI's reset confirmation.
    pub async fn reset(&self, confirm: bool) -> Result<SettingsChanges> {
        let mut args = command(&["settings", "reset"]);
        if confirm {
            args.push("--yes".into());
        }
        protocol::changes(self.0.request(args, None).await?)
    }
}
