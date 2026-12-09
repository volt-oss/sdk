use crate::{
    ErrorKind, ErrorResult, Operation, OperationRef, ProgressEvent, Result, UpdateCheckResult,
    UpdateResult, UpdateTarget, Volt, VoltError, WaitOptions,
    arguments::{self, command},
    client::ignore_progress,
    protocol,
};
use serde_json::json;
use std::future::Future;
use tokio::time::Instant;

/// Update checks, installation handoff, and recorded operation control.
pub struct Updates<'a>(pub(crate) &'a Volt);
impl Updates<'_> {
    /// Check releases without installing; app checks do not start or stop the service.
    pub async fn check(&self, target: UpdateTarget) -> Result<UpdateCheckResult> {
        let mut args = command(&["update"]);
        args.extend(target.arguments());
        args.push("--check".into());
        let data = self.0.request(args, None).await?;
        if target == UpdateTarget::All {
            Ok(UpdateCheckResult::All(protocol::update_batch(data)?))
        } else {
            Ok(UpdateCheckResult::Single(protocol::check(
                protocol::field(&data, "check")?,
            )?))
        }
    }
    /// Apply updates. An app update closes the desktop and stops its service.
    /// `All` delegates ordering and dependent skips to the CLI.
    pub async fn apply(&self, target: UpdateTarget) -> Result<UpdateResult> {
        self.apply_with_progress(target, ignore_progress).await
    }
    /// Apply updates while awaiting ordered progress callbacks.
    pub async fn apply_with_progress<F, Fut>(
        &self,
        target: UpdateTarget,
        callback: F,
    ) -> Result<UpdateResult>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        let mut args = command(&["update"]);
        args.extend(target.arguments());
        let data = self.0.maintenance(args, callback).await?;
        if target == UpdateTarget::All {
            Ok(UpdateResult::All(protocol::update_batch(data)?))
        } else if let Some(check) = data.get("check") {
            Ok(UpdateResult::UpToDate(protocol::check(check.clone())?))
        } else {
            Ok(UpdateResult::Operation(Box::new(protocol::operation(
                protocol::field(&data, "operation")?,
            )?)))
        }
    }
    fn identity(&self, operation: OperationRef) -> Result<(String, Option<Operation>)> {
        match operation {
            OperationRef::Id(id) => {
                arguments::id(&id)?;
                let previous = self.0.process.known(&id);
                Ok((id, previous))
            }
            OperationRef::Snapshot(operation) => {
                arguments::id(&operation.id)?;
                if operation
                    .status_executable
                    .as_ref()
                    .is_some_and(|path| !path.is_absolute())
                {
                    return Err(VoltError::invalid(
                        "status_executable must be an absolute path",
                    ));
                }
                let id = operation.id.clone();
                self.0.process.remember((*operation).clone());
                Ok((id, Some(*operation)))
            }
        }
    }
    async fn control(
        &self,
        action: &str,
        operation: OperationRef,
        deadline: Option<Instant>,
    ) -> Result<Operation> {
        let (id, previous) = self.identity(operation)?;
        let helper = previous
            .as_ref()
            .filter(|p| {
                p.target == "app"
                    && (!p.finished()
                        || matches!(p.phase.as_str(), "failed" | "interrupted")
                        || action == "rollback")
            })
            .and_then(|p| p.status_executable.as_deref());
        let args = command(&["update", action, "--", &id]);
        let result = self
            .0
            .request_with(args.clone(), None, helper, deadline)
            .await;
        let data = match result {
            Err(error)
                if helper.is_some()
                    && action == "status"
                    && error.kind == ErrorKind::CliNotFound =>
            {
                self.0.request_with(args, None, None, deadline).await?
            }
            result => result?,
        };
        let operation = protocol::operation(protocol::field(&data, "operation")?)?;
        self.0.process.remember(operation.clone());
        Ok(operation)
    }
    /// Read an operation, using a saved helper while the main CLI is being replaced.
    /// A successful read can describe a failed operation; inspect its phase and error.
    pub async fn status(&self, operation: impl Into<OperationRef>) -> Result<Operation> {
        self.control("status", operation.into(), None).await
    }
    /// Request safe cancellation. Already scheduled app installers can refuse it.
    pub async fn cancel(&self, operation: impl Into<OperationRef>) -> Result<Operation> {
        self.control("cancel", operation.into(), None).await
    }
    /// Explicitly retry a pending app rollback using the saved helper.
    pub async fn rollback(&self, operation: impl Into<OperationRef>) -> Result<Operation> {
        let (id, previous) = self.identity(operation.into())?;
        let previous = match previous {
            Some(operation) => operation,
            None => self.status(id).await?,
        };
        self.control("rollback", previous.into(), None).await
    }
    /// Return terminal state, including failure. Polling deadlines do not cancel work.
    pub async fn wait(
        &self,
        operation: impl Into<OperationRef>,
        options: WaitOptions,
    ) -> Result<Operation> {
        if options.poll_interval.is_zero() || options.timeout.is_some_and(|v| v.is_zero()) {
            return Err(VoltError::invalid(
                "Polling timeout and interval must be positive",
            ));
        }
        let deadline = options
            .timeout
            .map(|v| {
                Instant::now()
                    .checked_add(v)
                    .ok_or_else(|| VoltError::invalid("Polling timeout is too large"))
            })
            .transpose()?;
        let (id, mut current) = self.identity(operation.into())?;
        loop {
            self.0.process.ensure_open()?;
            if current.as_ref().is_some_and(Operation::finished) {
                return Ok(current.expect("terminal operation was checked"));
            }
            if deadline.is_some_and(|end| Instant::now() >= end) {
                return Err(wait_timeout(&id, current));
            }
            let reference = current
                .clone()
                .map(OperationRef::from)
                .unwrap_or_else(|| OperationRef::Id(id.clone()));
            match self.control("status", reference, deadline).await {
                Ok(operation) => current = Some(operation),
                Err(error)
                    if error.kind == ErrorKind::Timeout
                        && deadline.is_some_and(|end| Instant::now() >= end) =>
                {
                    return Err(wait_timeout(&id, current));
                }
                Err(error) => return Err(error),
            }
            if current.as_ref().is_some_and(Operation::finished) {
                return Ok(current.expect("terminal operation was checked"));
            }
            let delay = deadline.map_or(options.poll_interval, |end| {
                options
                    .poll_interval
                    .min(end.saturating_duration_since(Instant::now()))
            });
            self.0.process.sleep(delay).await?;
        }
    }
}

fn wait_timeout(id: &str, current: Option<Operation>) -> VoltError {
    let mut error = VoltError::new(
        ErrorKind::Timeout,
        "TIMEOUT",
        "Timed out waiting for the operation. It was not cancelled",
    );
    error.data = json!({"operationId": id});
    error.result = current.map(|v| Box::new(ErrorResult::Operation(Box::new(v))));
    error
}
