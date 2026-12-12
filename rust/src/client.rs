use crate::{
    AccountTargets, AuthState, BatchResult, Credentials, EventStream, LaunchOptions, ProgressEvent,
    ReadyResult, Result, Status, Target, Targets, VoltError,
    arguments::{self, command},
    executable,
    process::{CommandMode, Message, Options, Process, Session},
    protocol,
    resources::{Accounts, Clients, Files, Logs, Roblox, Service, Settings, Updates},
};
use serde_json::Value;
use std::{
    ffi::OsString,
    future::Future,
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::time::Instant;

/// Async client sharing the installed desktop's accounts, login, and service.
///
/// Calls may run concurrently. Dropping the client signals cleanup; await
/// `close()` for deterministic cleanup before shutting down its Tokio runtime.
pub struct Volt {
    pub(crate) process: Process,
}

/// Passive client configuration. Timeouts must be positive.
#[derive(Default)]
pub struct VoltBuilder {
    options: Options,
}

impl VoltBuilder {
    pub fn executable(mut self, path: impl Into<PathBuf>) -> Self {
        self.options.executable = path.into();
        self
    }
    /// CLI request timeout, rounded up to milliseconds; maximum 24 hours.
    pub fn timeout(mut self, timeout: Duration) -> Self {
        self.options.timeout = Some(timeout);
        self
    }
    /// Overall child deadline, including idle subscriptions. Unset by default.
    pub fn process_timeout(mut self, timeout: Duration) -> Self {
        self.options.process_timeout = Some(timeout);
        self
    }
    pub fn cwd(mut self, path: impl Into<PathBuf>) -> Self {
        self.options.cwd = Some(path.into());
        self
    }
    /// Set an environment variable for CLI children, without changing this process.
    pub fn env(mut self, name: impl Into<OsString>, value: impl Into<OsString>) -> Self {
        self.options.env.insert(name.into(), value.into());
        self
    }
    pub fn build(self) -> Result<Volt> {
        executable::validate(&self.options.executable)?;
        if self
            .options
            .timeout
            .is_some_and(|v| v.is_zero() || v > Duration::from_secs(86_400))
            || self.options.process_timeout.is_some_and(|v| v.is_zero())
        {
            return Err(VoltError::invalid(
                "Timeouts must be positive; CLI request timeout cannot exceed 24 hours",
            ));
        }
        let mut options = self.options;
        if let Some(cwd) = &options.cwd {
            if !cwd.is_dir() {
                return Err(VoltError::invalid("cwd must be an existing directory"));
            }
            options.cwd = Some(cwd.canonicalize().map_err(VoltError::io)?);
        }
        Ok(Volt {
            process: Process::new(options),
        })
    }
}

impl Default for Volt {
    fn default() -> Self {
        Self::new()
    }
}
impl Drop for Volt {
    fn drop(&mut self) {
        self.process.signal_close();
    }
}

impl Volt {
    /// Construct a passive client using `volt` on PATH and the CLI's default timeout.
    pub fn new() -> Self {
        Self {
            process: Process::new(Options::default()),
        }
    }
    pub fn builder() -> VoltBuilder {
        VoltBuilder::default()
    }
    /// Reap owned CLI children and await interrupted maintenance cleanup.
    pub async fn close(&self) -> Result<()> {
        self.process.close().await;
        Ok(())
    }
    pub fn accounts(&self) -> Accounts<'_> {
        Accounts(self)
    }
    pub fn clients(&self) -> Clients<'_> {
        Clients(self)
    }
    pub fn settings(&self) -> Settings<'_> {
        Settings(self)
    }
    pub fn logs(&self) -> Logs<'_> {
        Logs(self)
    }
    pub fn files(&self) -> Files<'_> {
        Files(self)
    }
    pub fn roblox(&self) -> Roblox<'_> {
        Roblox(self)
    }
    pub fn service(&self) -> Service<'_> {
        Service(self)
    }
    pub fn updates(&self) -> Updates<'_> {
        Updates(self)
    }

    /// Read cached login and service state without starting the service.
    pub async fn status(&self) -> Result<Status> {
        protocol::decode(self.request(command(&["status"]), None).await?)
    }
    /// Passwords use stdin. `None` supports CLI builds without authentication.
    pub async fn login(&self, credentials: Option<Credentials>) -> Result<AuthState> {
        let mut args = command(&["login"]);
        let input = if let Some(credentials) = credentials {
            arguments::id(&credentials.username)?;
            if credentials.password.is_empty() || credentials.password.contains(['\r', '\n', '\0'])
            {
                return Err(VoltError::invalid(
                    "Password must be nonempty and contain no newlines or null bytes",
                ));
            }
            args.extend([
                format!("--username={}", credentials.username),
                "--password-stdin".into(),
            ]);
            Some(arguments::text_input(
                &(credentials.password + "\n"),
                16 * 1024,
            )?)
        } else {
            None
        };
        protocol::decode(self.request(args, input).await?)
    }
    /// Clear the shared login state; a remote failure can retain the signed-out state.
    pub async fn logout(&self) -> Result<AuthState> {
        protocol::decode(self.request(command(&["logout"]), None).await?)
    }
    /// Check the saved session. An offline result does not verify its validity.
    pub async fn whoami(&self) -> Result<AuthState> {
        protocol::decode(self.request(command(&["whoami"]), None).await?)
    }
    /// Launch saved accounts, using optional overrides without changing saved defaults.
    /// With `options.wait`, wait for connection; a timeout does not undo an accepted launch.
    pub async fn launch(
        &self,
        accounts: AccountTargets,
        options: LaunchOptions,
    ) -> Result<BatchResult> {
        let mut args = command(&["launch"]);
        if options.wait {
            args.push("--wait".into());
        }
        if let Some(value) = options.place_id {
            arguments::id(&value)?;
            args.push(format!("--place={value}"));
        }
        if let Some(value) = options.private_server {
            arguments::id(&value)?;
            args.push(format!("--private-server={value}"));
        }
        args.extend(accounts.arguments()?);
        protocol::decode(self.request(args, None).await?)
    }
    /// Stop and launch one saved account. Set `wait` to wait for connection.
    pub async fn relaunch(&self, account: &str, wait: bool) -> Result<BatchResult> {
        arguments::id(account)?;
        let mut args = command(&["relaunch"]);
        if wait {
            args.push("--wait".into());
        }
        args.extend(command(&["--", account]));
        protocol::decode(self.request(args, None).await?)
    }
    /// Wait for an account or client to connect, without launching it.
    pub async fn wait(&self, target: Target) -> Result<ReadyResult> {
        let mut args = command(&["wait"]);
        args.extend(target.arguments(true)?);
        protocol::decode(self.request(args, None).await?)
    }
    /// Deliver source through stdin. Successful delivery does not mean execution completed.
    pub async fn run(&self, source: &str, targets: Targets) -> Result<BatchResult> {
        let mut args = command(&["run", "--stdin"]);
        args.extend(targets.arguments(false)?);
        protocol::decode(
            self.request(args, Some(arguments::text_input(source, 16 * 1024 * 1024)?))
                .await?,
        )
    }
    /// Deliver a script file. The CLI resolves relative paths from the configured cwd.
    pub async fn run_file(&self, path: impl AsRef<Path>, targets: Targets) -> Result<BatchResult> {
        let mut args = command(&["run"]);
        args.extend(targets.arguments(false)?);
        args.extend(["--".into(), arguments::path(path.as_ref())?]);
        protocol::decode(self.request(args, None).await?)
    }
    /// Stop selected instances and their pending account launches.
    /// `Targets::All` selects all saved accounts, including pending launches.
    pub async fn stop(&self, targets: Targets) -> Result<BatchResult> {
        self.stop_with_wait(targets, false).await
    }
    /// Stop selected instances and wait for their processes and client state to clear.
    /// The configured CLI timeout bounds each target's completion wait.
    pub async fn stop_and_wait(&self, targets: Targets) -> Result<BatchResult> {
        self.stop_with_wait(targets, true).await
    }
    async fn stop_with_wait(&self, targets: Targets, wait: bool) -> Result<BatchResult> {
        let mut args = command(&["stop"]);
        if wait {
            args.push("--wait".into());
        }
        args.extend(targets.arguments(true)?);
        protocol::decode(self.request(args, None).await?)
    }
    /// Lazy public state subscription. Poll or call `next()` to launch the CLI.
    pub fn events(&self) -> Result<EventStream> {
        EventStream::new(self.process.clone(), command(&["events"]))
    }

    pub(crate) async fn request(&self, args: Vec<String>, input: Option<Vec<u8>>) -> Result<Value> {
        self.request_with(args, input, None, None).await
    }
    pub(crate) async fn request_with(
        &self,
        args: Vec<String>,
        input: Option<Vec<u8>>,
        executable: Option<&Path>,
        deadline: Option<Instant>,
    ) -> Result<Value> {
        let mut session =
            self.process
                .start(args, input, CommandMode::Request, executable, deadline)?;
        let mut stdout = Vec::new();
        while let Some(message) = session.messages.recv().await {
            if let Message::Stdout(bytes) = message {
                stdout.extend(bytes);
            }
        }
        self.finish_request(&mut session, &stdout).await
    }
    async fn finish_request(&self, session: &mut Session, stdout: &[u8]) -> Result<Value> {
        let outcome = session.finish().await;
        if let Some(error) = outcome.error {
            return Err(error);
        }
        let result = protocol::envelope(stdout, outcome.exit_code, &outcome.stderr, false);
        match &result {
            Ok(data) => self.process.remember_data(data),
            Err(error) => self.process.remember_data(&error.data),
        }
        result
    }
    pub(crate) async fn maintenance<F, Fut>(
        &self,
        args: Vec<String>,
        mut callback: F,
    ) -> Result<Value>
    where
        F: FnMut(ProgressEvent) -> Fut,
        Fut: Future<Output = Result<()>>,
    {
        let mut session = self
            .process
            .start(args, None, CommandMode::Maintenance, None, None)?;
        let mut stdout = Vec::new();
        while let Some(message) = session.messages.recv().await {
            let result = match message {
                Message::Stdout(bytes) => {
                    stdout.extend(bytes);
                    Ok(())
                }
                Message::Progress(sample) => callback(sample).await,
            };
            if let Err(error) = result {
                session.cancel();
                let outcome = session.finish().await;
                return Err(outcome.enrich(error));
            }
        }
        self.finish_request(&mut session, &stdout).await
    }
}

pub(crate) async fn ignore_progress(_: ProgressEvent) -> Result<()> {
    Ok(())
}
