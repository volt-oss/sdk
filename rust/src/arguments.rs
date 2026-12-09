use crate::{JsonObject, Result, VoltError};
use std::{collections::HashSet, fmt, path::Path};

/// Saved accounts, or every saved account. Empty lists are rejected.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AccountTargets {
    Accounts(Vec<String>),
    All,
}

/// Exactly one target kind. `All` follows the selected command's CLI semantics.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Targets {
    Accounts(Vec<String>),
    Clients(Vec<String>),
    All,
}

/// One saved account or one client.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Target {
    Account(String),
    Client(String),
}

/// Login credentials. Debug output omits the password.
#[derive(Clone)]
pub struct Credentials {
    pub username: String,
    pub password: String,
}

impl Credentials {
    pub fn new(username: impl Into<String>, password: impl Into<String>) -> Self {
        Self {
            username: username.into(),
            password: password.into(),
        }
    }
}

impl fmt::Debug for Credentials {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Credentials")
            .field("username", &self.username)
            .finish_non_exhaustive()
    }
}

/// A settings/configuration object, or original UTF-8 document text.
#[derive(Clone, Debug)]
pub enum Document {
    Json(JsonObject),
    Text(String),
}

impl From<JsonObject> for Document {
    fn from(value: JsonObject) -> Self {
        Self::Json(value)
    }
}
impl From<String> for Document {
    fn from(value: String) -> Self {
        Self::Text(value)
    }
}
impl From<&str> for Document {
    fn from(value: &str) -> Self {
        Self::Text(value.into())
    }
}
impl Document {
    pub(crate) fn input(self) -> Result<Vec<u8>> {
        let text = match self {
            Self::Json(value) => serde_json::to_string(&value).map_err(VoltError::io)?,
            Self::Text(value) => value,
        };
        text_input(&text, 16 * 1024 * 1024)
    }
}

pub(crate) fn id(value: &str) -> Result<()> {
    if value.trim().is_empty() || value.contains('\0') {
        return Err(VoltError::invalid(
            "IDs and keys must be nonempty and contain no null bytes",
        ));
    }
    Ok(())
}

fn ids(values: Vec<String>) -> Result<Vec<String>> {
    if values.is_empty() {
        return Err(VoltError::invalid("Select at least one target"));
    }
    let mut seen = HashSet::new();
    let mut unique = Vec::new();
    for value in values {
        id(&value)?;
        if seen.insert(value.clone()) {
            unique.push(value);
        }
    }
    Ok(unique)
}

impl AccountTargets {
    pub(crate) fn arguments(self) -> Result<Vec<String>> {
        match self {
            Self::All => Ok(vec!["--all".into()]),
            Self::Accounts(values) => Ok([vec!["--".into()], ids(values)?].concat()),
        }
    }
}
impl Targets {
    pub(crate) fn arguments(self, positional_accounts: bool) -> Result<Vec<String>> {
        match self {
            Self::All => Ok(vec!["--all".into()]),
            Self::Accounts(values) if positional_accounts => {
                AccountTargets::Accounts(values).arguments()
            }
            Self::Accounts(values) => Ok(ids(values)?
                .into_iter()
                .map(|v| format!("--account={v}"))
                .collect()),
            Self::Clients(values) => Ok(ids(values)?
                .into_iter()
                .map(|v| format!("--client={v}"))
                .collect()),
        }
    }
}
impl Target {
    pub(crate) fn arguments(self, positional_account: bool) -> Result<Vec<String>> {
        match self {
            Self::Account(value) => {
                id(&value)?;
                Ok(if positional_account {
                    vec!["--".into(), value]
                } else {
                    vec![format!("--account={value}")]
                })
            }
            Self::Client(value) => {
                id(&value)?;
                Ok(vec![format!("--client={value}")])
            }
        }
    }
}

pub(crate) fn text_input(value: &str, limit: usize) -> Result<Vec<u8>> {
    if value.len() > limit {
        return Err(VoltError::invalid(format!(
            "Input exceeds the CLI's {limit}-byte limit"
        )));
    }
    Ok(value.as_bytes().to_vec())
}

pub(crate) fn path(value: &Path) -> Result<String> {
    let text = value
        .to_str()
        .ok_or_else(|| VoltError::invalid("CLI paths must be valid UTF-8"))?;
    if text.is_empty() || text.contains('\0') {
        return Err(VoltError::invalid(
            "Paths must be nonempty and contain no null bytes",
        ));
    }
    Ok(text.into())
}

pub(crate) fn command(values: &[&str]) -> Vec<String> {
    values.iter().map(|v| (*v).into()).collect()
}
