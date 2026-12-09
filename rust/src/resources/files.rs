use crate::{
    InstallationStatus, Operation, ProgressEvent, Result, Volt, arguments::command,
    client::ignore_progress, protocol,
};
use std::future::Future;

/// Inspect and maintain Volt Files for the selected Roblox installation.
pub struct Files<'a>(pub(crate) &'a Volt);
impl Files<'_> {
    /// Read installation paths and individual file versions.
    pub async fn status(&self) -> Result<InstallationStatus> {
        protocol::decode(protocol::field(
            &self.0.request(command(&["files"]), None).await?,
            "installation",
        )?)
    }
    /// Install current releases. The CLI rejects changes while clients are running.
    pub async fn install(&self) -> Result<Operation> {
        self.install_with_progress(ignore_progress).await
    }
    /// Restore Roblox's original files; the SDK does not close games.
    pub async fn uninstall(&self) -> Result<Operation> {
        self.uninstall_with_progress(ignore_progress).await
    }
    /// Restore compatible cached files without downloading. No compatible cache is a no-op.
    pub async fn restore(&self) -> Result<Operation> {
        self.restore_with_progress(ignore_progress).await
    }
    /// Install while awaiting ordered progress callbacks.
    pub async fn install_with_progress<F, Fut>(&self, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action("install", callback).await
    }
    /// Uninstall while awaiting ordered progress callbacks.
    pub async fn uninstall_with_progress<F, Fut>(&self, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action("uninstall", callback).await
    }
    /// Restore cached files while awaiting ordered progress callbacks.
    pub async fn restore_with_progress<F, Fut>(&self, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action("restore", callback).await
    }
    async fn action<F, Fut>(&self, action: &str, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        protocol::operation(protocol::field(
            &self
                .0
                .maintenance(command(&["files", action]), callback)
                .await?,
            "operation",
        )?)
    }
}
