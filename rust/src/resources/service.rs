use crate::{Result, ServiceStatus, Volt, arguments::command, protocol};

/// Explicit lifecycle control of the shared service; closing the SDK is separate.
pub struct Service<'a>(pub(crate) &'a Volt);
impl Service<'_> {
    /// Passive read; does not start the service.
    pub async fn status(&self) -> Result<ServiceStatus> {
        protocol::service(self.0.request(command(&["service"]), None).await?)
    }
    /// Start or reuse the shared service.
    pub async fn start(&self) -> Result<ServiceStatus> {
        protocol::service(self.0.request(command(&["service", "start"]), None).await?)
    }
    /// Stop the shared service while leaving games running. Set `wait` for safe cleanup.
    pub async fn stop(&self, wait: bool) -> Result<ServiceStatus> {
        let mut args = command(&["service", "stop"]);
        if wait {
            args.push("--wait".into());
        }
        protocol::service(self.0.request(args, None).await?)
    }
}
