use crate::{
    Account, AccountImportResult, AccountTargets, BatchResult, JsonValue, Result, Volt,
    arguments::{self, command},
    protocol,
    resources::AccountConfig,
};
use std::path::Path;

/// Saved accounts. Account commands can start the shared service automatically.
pub struct Accounts<'a>(pub(crate) &'a Volt);

impl<'a> Accounts<'a> {
    /// Shared account defaults, groups, and saved private servers.
    pub fn config(&self) -> AccountConfig<'a> {
        AccountConfig(self.0)
    }
    /// Read all saved accounts. An empty list is a successful result.
    pub async fn list(&self) -> Result<Vec<Account>> {
        protocol::decode(protocol::field(
            &self.0.request(command(&["accounts"]), None).await?,
            "accounts",
        )?)
    }
    /// Read one exact saved account ID, including IDs beginning with a dash.
    pub async fn get(&self, account: &str) -> Result<Account> {
        arguments::id(account)?;
        protocol::decode(protocol::field(
            &self
                .0
                .request(command(&["accounts", "--", account]), None)
                .await?,
            "account",
        )?)
    }
    /// Import UTF-8 cookie text through stdin, retaining counts and per-line failures.
    pub async fn import_data(&self, document: &str) -> Result<AccountImportResult> {
        protocol::decode(
            self.0
                .request(
                    command(&["accounts", "import", "--stdin"]),
                    Some(arguments::text_input(document, 16 * 1024 * 1024)?),
                )
                .await?,
        )
    }
    /// Import cookies from a file read by the CLI, relative to its configured cwd.
    pub async fn import_file(&self, path: impl AsRef<Path>) -> Result<AccountImportResult> {
        protocol::decode(
            self.0
                .request(
                    vec![
                        "accounts".into(),
                        "import".into(),
                        format!("--file={}", arguments::path(path.as_ref())?),
                    ],
                    None,
                )
                .await?,
        )
    }
    /// Verify cookies for explicitly selected saved accounts.
    pub async fn check(&self, accounts: AccountTargets) -> Result<BatchResult> {
        self.action("check", accounts).await
    }
    /// Remove saved accounts. Running accounts must be stopped first.
    pub async fn remove(&self, accounts: AccountTargets) -> Result<BatchResult> {
        self.action("remove", accounts).await
    }
    async fn action(&self, action: &str, accounts: AccountTargets) -> Result<BatchResult> {
        let mut args = command(&["accounts", action]);
        args.extend(accounts.arguments()?);
        protocol::decode(self.0.request(args, None).await?)
    }
    /// Patch one CLI field, preserving other callers' unrelated edits.
    pub async fn set(&self, account: &str, key: &str, value: JsonValue) -> Result<Account> {
        arguments::id(account)?;
        arguments::id(key)?;
        let json = value.to_string();
        protocol::decode(protocol::field(
            &self
                .0
                .request(
                    command(&["accounts", "set", "--", account, key, &json]),
                    None,
                )
                .await?,
            "account",
        )?)
    }
}
