use crate::{
    ConfigOptions, Document, ExportResult, JsonObject, JsonValue, Result, Volt,
    arguments::{self, command},
    protocol,
};
use std::path::Path;

/// Account defaults, groups, and private servers; secret inclusion is explicit.
pub struct AccountConfig<'a>(pub(crate) &'a Volt);
impl AccountConfig<'_> {
    /// Read the full configuration with `None`, or one dotted key.
    pub async fn get(&self, key: Option<&str>, options: ConfigOptions) -> Result<JsonValue> {
        let mut args = command(&["accounts", "config", "get"]);
        if options.include_secrets {
            args.push("--include-secrets".into());
        }
        if let Some(key) = key {
            arguments::id(key)?;
            args.extend(command(&["--", key]));
        }
        let data = self.0.request(args, None).await?;
        if key.is_some() {
            let _: String = protocol::decode(protocol::field(&data, "key")?)?;
            protocol::field(&data, "value")
        } else {
            let object: JsonObject = protocol::decode(protocol::field(&data, "configuration")?)?;
            Ok(object.into())
        }
    }
    /// Patch a dotted configuration key using its native JSON value.
    pub async fn set(&self, key: &str, value: JsonValue) -> Result<JsonObject> {
        arguments::id(key)?;
        let data = self
            .0
            .request(
                command(&["accounts", "config", "set", "--", key, &value.to_string()]),
                None,
            )
            .await?;
        protocol::decode(protocol::field(&data, "configuration")?)
    }
    /// Import an object or UTF-8 document through stdin. Stale writes are not retried.
    pub async fn import_data(&self, document: impl Into<Document>) -> Result<JsonObject> {
        let data = self
            .0
            .request(
                command(&["accounts", "config", "import", "--stdin"]),
                Some(document.into().input()?),
            )
            .await?;
        protocol::decode(protocol::field(&data, "configuration")?)
    }
    /// Import a backup file, leaving revision checks and reading to the CLI.
    pub async fn import_file(&self, path: impl AsRef<Path>) -> Result<JsonObject> {
        let data = self
            .0
            .request(
                vec![
                    "accounts".into(),
                    "config".into(),
                    "import".into(),
                    format!("--file={}", arguments::path(path.as_ref())?),
                ],
                None,
            )
            .await?;
        protocol::decode(protocol::field(&data, "configuration")?)
    }
    /// Export a plain document. Set `include_secrets` for a restorable backup;
    /// the default redacted document omits private-server links and codes.
    pub async fn export(&self, options: ConfigOptions) -> Result<JsonObject> {
        let mut args = command(&["accounts", "config", "export"]);
        if options.include_secrets {
            args.push("--include-secrets".into());
        }
        protocol::decode(protocol::field(
            &self.0.request(args, None).await?,
            "configuration",
        )?)
    }
    /// Let the CLI write the export atomically, retaining its redaction indicator.
    pub async fn export_file(
        &self,
        path: impl AsRef<Path>,
        options: ConfigOptions,
    ) -> Result<ExportResult> {
        let mut args = vec![
            "accounts".into(),
            "config".into(),
            "export".into(),
            format!("--file={}", arguments::path(path.as_ref())?),
        ];
        if options.include_secrets {
            args.push("--include-secrets".into());
        }
        protocol::decode(self.0.request(args, None).await?)
    }
}
