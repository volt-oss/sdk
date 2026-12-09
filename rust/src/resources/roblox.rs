use crate::{
    Operation, ProgressEvent, Result, RobloxStatus, Volt,
    arguments::{self, command},
    client::ignore_progress,
    protocol,
};
use std::{future::Future, path::Path};

/// Inspect, select, install, or launch the Roblox installation used by Volt.
pub struct Roblox<'a>(pub(crate) &'a Volt);
impl Roblox<'_> {
    /// Read selection and support information; an unavailable support check stays `None`.
    pub async fn status(&self) -> Result<RobloxStatus> {
        protocol::roblox(self.0.request(command(&["roblox"]), None).await?)
    }
    /// Install the build supported by Volt, which can differ from the newest Roblox build.
    pub async fn install(&self) -> Result<Operation> {
        self.install_with_progress(ignore_progress).await
    }
    /// Launch the selected installation without choosing a saved account.
    pub async fn launch(&self) -> Result<Operation> {
        self.launch_with_progress(ignore_progress).await
    }
    /// Select an installation. Raw identifier syntax escapes Rust's `use` keyword.
    pub async fn r#use(&self, path: impl AsRef<Path>) -> Result<Operation> {
        self.use_with_progress(path, ignore_progress).await
    }
    /// Install while awaiting ordered progress callbacks.
    pub async fn install_with_progress<F, Fut>(&self, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action(command(&["install"]), callback).await
    }
    /// Launch while awaiting ordered progress callbacks.
    pub async fn launch_with_progress<F, Fut>(&self, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action(command(&["launch"]), callback).await
    }
    /// Select an installation folder while awaiting ordered progress callbacks.
    pub async fn use_with_progress<F, Fut>(
        &self,
        path: impl AsRef<Path>,
        callback: F,
    ) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        self.action(
            vec!["use".into(), "--".into(), arguments::path(path.as_ref())?],
            callback,
        )
        .await
    }
    async fn action<F, Fut>(&self, arguments: Vec<String>, callback: F) -> Result<Operation>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        let mut args = command(&["roblox"]);
        args.extend(arguments);
        protocol::operation(protocol::field(
            &self.0.maintenance(args, callback).await?,
            "operation",
        )?)
    }
}
