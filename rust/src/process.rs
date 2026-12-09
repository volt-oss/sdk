//! Own CLI children until they are reaped, even when their caller is cancelled.
use crate::{
    ErrorKind, ErrorResult, Operation, ProgressEvent, Result, VoltError, executable, protocol,
};
use std::{
    collections::{BTreeMap, HashMap, VecDeque},
    ffi::OsString,
    future::Future,
    path::{Path, PathBuf},
    pin::Pin,
    process::Stdio,
    sync::{Arc, Mutex, MutexGuard},
    task::{Context, Poll},
    time::Duration,
};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWriteExt},
    process::{Child, Command},
    sync::{mpsc, oneshot, watch},
    task::JoinSet,
    time::Instant,
};

const STDERR_LIMIT: usize = 65_536;

pub(crate) fn lock<T>(value: &Mutex<T>) -> MutexGuard<'_, T> {
    value.lock().unwrap_or_else(|error| error.into_inner())
}

#[derive(Clone, Debug)]
pub(crate) struct Options {
    pub executable: PathBuf,
    pub timeout: Option<Duration>,
    pub process_timeout: Option<Duration>,
    pub cwd: Option<PathBuf>,
    pub env: BTreeMap<OsString, OsString>,
}

impl Default for Options {
    fn default() -> Self {
        Self {
            executable: "volt".into(),
            timeout: None,
            process_timeout: None,
            cwd: None,
            env: BTreeMap::new(),
        }
    }
}

#[derive(Clone)]
struct Control {
    stop: watch::Sender<bool>,
    done: watch::Receiver<bool>,
}

#[derive(Default)]
struct State {
    closed: bool,
    next: u64,
    children: HashMap<u64, Control>,
}

struct Inner {
    options: Options,
    executable: Mutex<Option<PathBuf>>,
    state: Mutex<State>,
    operations: Mutex<VecDeque<Operation>>,
    closed: tokio::sync::Notify,
}

#[derive(Clone)]
pub(crate) struct Process(Arc<Inner>);

pub(crate) enum Message {
    Stdout(Vec<u8>),
    Progress(ProgressEvent),
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum CommandMode {
    Request,
    Maintenance,
}

enum PipeKind {
    Stdout(Option<Arc<Mutex<Vec<u8>>>>),
    Stderr {
        progress: bool,
        active: Arc<Mutex<Option<String>>>,
    },
}

#[derive(Clone, Default)]
pub(crate) struct Outcome {
    pub exit_code: Option<i32>,
    pub stderr: String,
    pub error: Option<VoltError>,
    pub cleanup: Option<(Operation, serde_json::Value)>,
}

impl Outcome {
    pub fn enrich(&self, mut error: VoltError) -> VoltError {
        error.exit_code = self.exit_code;
        error.stderr = self.stderr.clone().into();
        if error.kind == ErrorKind::Other {
            error.kind = protocol::kind(&error.code, self.exit_code);
        }
        if let Some((operation, data)) = &self.cleanup {
            error.result = Some(Box::new(ErrorResult::Operation(Box::new(
                operation.clone(),
            ))));
            if error.data.is_null() {
                error.data = data.clone();
            }
        } else if error.data.is_null() {
            if let Some(original) = &self.error {
                error.data = original.data.clone();
            }
        }
        error
    }
}

pub(crate) struct Session {
    pub messages: mpsc::Receiver<Message>,
    stop: watch::Sender<bool>,
    result: oneshot::Receiver<Outcome>,
    outcome: Option<Outcome>,
}

impl Session {
    pub fn cancel(&self) {
        let _ = self.stop.send(true);
    }

    pub fn completed_error(&mut self) -> Option<VoltError> {
        if self.outcome.is_none() {
            match self.result.try_recv() {
                Ok(outcome) => self.outcome = Some(outcome),
                Err(oneshot::error::TryRecvError::Empty) => {}
                Err(oneshot::error::TryRecvError::Closed) => {
                    self.outcome = Some(Outcome {
                        error: Some(VoltError::io("CLI supervisor stopped unexpectedly")),
                        ..Outcome::default()
                    })
                }
            }
        }
        self.outcome
            .as_ref()
            .and_then(|outcome| outcome.error.clone())
    }

    pub fn poll_finish(&mut self, cx: &mut Context<'_>) -> Poll<Outcome> {
        if let Some(outcome) = &self.outcome {
            return Poll::Ready(outcome.clone());
        }
        match Pin::new(&mut self.result).poll(cx) {
            Poll::Pending => Poll::Pending,
            Poll::Ready(value) => {
                let outcome = value.unwrap_or_else(|_| Outcome {
                    error: Some(VoltError::io("CLI supervisor stopped unexpectedly")),
                    ..Outcome::default()
                });
                self.outcome = Some(outcome.clone());
                Poll::Ready(outcome)
            }
        }
    }

    pub async fn finish(&mut self) -> Outcome {
        std::future::poll_fn(|cx| self.poll_finish(cx)).await
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        if self.outcome.is_none() {
            self.cancel();
        }
    }
}

impl Process {
    pub fn new(options: Options) -> Self {
        Self(Arc::new(Inner {
            options,
            executable: Mutex::new(None),
            state: Mutex::new(State::default()),
            operations: Mutex::new(VecDeque::new()),
            closed: tokio::sync::Notify::new(),
        }))
    }

    pub fn ensure_open(&self) -> Result<()> {
        if lock(&self.0.state).closed {
            return Err(VoltError::new(
                ErrorKind::Closed,
                "CLIENT_CLOSED",
                "This Volt client is closed",
            ));
        }
        Ok(())
    }

    pub fn remember(&self, operation: Operation) {
        let mut operations = lock(&self.0.operations);
        operations.retain(|known| known.id != operation.id);
        operations.push_back(operation);
        if operations.len() > 64 {
            operations.pop_front();
        }
    }

    pub fn known(&self, id: &str) -> Option<Operation> {
        lock(&self.0.operations)
            .iter()
            .find(|value| value.id == id)
            .cloned()
    }

    pub fn remember_data(&self, data: &serde_json::Value) {
        match protocol::error_result(data) {
            Some(ErrorResult::Operation(operation)) => self.remember(*operation),
            Some(ErrorResult::Updates(batch)) => {
                for result in batch.results {
                    if let Some(operation) = result.operation {
                        self.remember(operation);
                    }
                }
            }
            _ => {}
        }
    }

    pub fn signal_close(&self) {
        let mut state = lock(&self.0.state);
        state.closed = true;
        for control in state.children.values() {
            let _ = control.stop.send(true);
        }
        self.0.closed.notify_waiters();
    }

    pub async fn sleep(&self, duration: Duration) -> Result<()> {
        let closed = self.0.closed.notified();
        tokio::pin!(closed);
        closed.as_mut().enable();
        self.ensure_open()?;
        tokio::select! {
            _ = tokio::time::sleep(duration) => self.ensure_open(),
            _ = closed => self.ensure_open(),
        }
    }

    pub async fn close(&self) {
        self.signal_close();
        let controls: Vec<_> = lock(&self.0.state).children.values().cloned().collect();
        for mut control in controls {
            while !*control.done.borrow_and_update() {
                if control.done.changed().await.is_err() {
                    break;
                }
            }
        }
    }

    fn executable(&self, override_path: Option<&Path>) -> Result<PathBuf> {
        if let Some(path) = override_path {
            return executable::resolve(path, &self.0.options.env);
        }
        let mut executable = lock(&self.0.executable);
        if let Some(path) = executable.as_ref() {
            return Ok(path.clone());
        }
        let path = executable::resolve(&self.0.options.executable, &self.0.options.env)?;
        *executable = Some(path.clone());
        Ok(path)
    }

    fn command(&self, args: &[String], executable: Option<&Path>) -> Result<Command> {
        let mut command = Command::new(self.executable(executable)?);
        command.args(["--json", "--no-input"]);
        if let Some(timeout) = self.0.options.timeout {
            command.args([
                "--timeout",
                &format!("{}ms", timeout.as_nanos().div_ceil(1_000_000)),
            ]);
        }
        command
            .args(args)
            .envs(&self.0.options.env)
            .kill_on_drop(true);
        if let Some(cwd) = &self.0.options.cwd {
            command.current_dir(cwd);
        }
        #[cfg(windows)]
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        Ok(command)
    }

    pub fn start(
        &self,
        args: Vec<String>,
        input: Option<Vec<u8>>,
        mode: CommandMode,
        executable: Option<&Path>,
        deadline: Option<Instant>,
    ) -> Result<Session> {
        let maintenance = mode == CommandMode::Maintenance;
        self.ensure_open()?;
        tokio::runtime::Handle::try_current().map_err(|_| {
            VoltError::new(
                ErrorKind::CliExecution,
                "TOKIO_REQUIRED",
                "Run Volt calls inside a Tokio runtime with I/O and time enabled",
            )
        })?;
        let deadline = match self.0.options.process_timeout {
            Some(timeout) => {
                let own = Instant::now()
                    .checked_add(timeout)
                    .ok_or_else(|| VoltError::invalid("Process timeout is too large"))?;
                Some(deadline.map_or(own, |value| value.min(own)))
            }
            None => deadline,
        };
        let mut command = self.command(&args, executable)?;
        command
            .stdin(if input.is_some() {
                Stdio::piped()
            } else {
                Stdio::null()
            })
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        // Closing and spawning are serialized through registration; no child can
        // be created after close takes its snapshot of active work.
        let mut state = lock(&self.0.state);
        if state.closed {
            return Err(VoltError::new(
                ErrorKind::Closed,
                "CLIENT_CLOSED",
                "This Volt client is closed",
            ));
        }
        let mut child = command.spawn().map_err(|error| {
            VoltError::new(
                ErrorKind::CliExecution,
                "CLI_START_FAILED",
                format!("Could not start Volt: {error}"),
            )
        })?;
        let (stop, cancel) = watch::channel(false);
        let (done_sender, done) = watch::channel(false);
        let (sender, messages) = mpsc::channel(64);
        let (result_sender, result) = oneshot::channel();
        let active = Arc::new(Mutex::new(None::<String>));
        let diagnostics = Arc::new(Mutex::new(Vec::new()));
        let captured = maintenance.then(|| Arc::new(Mutex::new(Vec::new())));
        let mut readers = JoinSet::new();
        if let Some(stdout) = child.stdout.take() {
            readers.spawn(read_pipe(
                stdout,
                sender.clone(),
                cancel.clone(),
                diagnostics.clone(),
                PipeKind::Stdout(captured.clone()),
            ));
        }
        if let Some(stderr) = child.stderr.take() {
            readers.spawn(read_pipe(
                stderr,
                sender.clone(),
                cancel.clone(),
                diagnostics.clone(),
                PipeKind::Stderr {
                    progress: maintenance,
                    active: active.clone(),
                },
            ));
        }
        if let Some(mut stdin) = child.stdin.take() {
            let mut cancelled = cancel.clone();
            readers.spawn(async move {
                tokio::select! {
                    result = async { stdin.write_all(&input.unwrap_or_default()).await?; stdin.shutdown().await } => {
                        match result { Err(error) if error.kind() != std::io::ErrorKind::BrokenPipe => Err(VoltError::io(error)), _ => Ok(()) }
                    }
                    _ = cancelled.changed() => Ok(()),
                }
            });
        }
        drop(sender);
        let key = state.next;
        state.next += 1;
        state.children.insert(
            key,
            Control {
                stop: stop.clone(),
                done,
            },
        );
        drop(state);
        let process = self.clone();
        let observed = active.clone();
        let supervisor_stop = stop.clone();
        tokio::spawn(async move {
            let mut outcome =
                supervise(&mut child, &mut readers, cancel, &supervisor_stop, deadline).await;
            outcome.stderr = String::from_utf8_lossy(&lock(&diagnostics)).into_owned();
            if let Some(captured) = captured {
                if outcome.error.is_none() {
                    // Validate before finishing supervision, so malformed final
                    // output can still trigger owned installation cleanup.
                    let parsed = protocol::envelope(
                        &lock(&captured),
                        outcome.exit_code,
                        &outcome.stderr,
                        false,
                    );
                    let validation = match parsed {
                        Ok(data) if data.get("operation").is_some() => {
                            protocol::operation(data["operation"].clone()).map(|_| ())
                        }
                        Ok(data) if data.get("results").is_some() => {
                            protocol::update_batch(data).map(|_| ())
                        }
                        Ok(_) => Ok(()),
                        Err(error) if error.kind == ErrorKind::Protocol => Err(error),
                        Err(_) => Ok(()),
                    };
                    if let Err(error) = validation {
                        outcome.error = Some(error);
                    }
                }
            }
            let operation_id = lock(&observed).clone();
            if maintenance && outcome.error.is_some() {
                if let Some(id) = operation_id {
                    if let Ok((operation, data)) = process.cancel_operation(&id).await {
                        process.remember(operation.clone());
                        outcome.cleanup = Some((operation, data));
                    } else if let Some(error) = &mut outcome.error {
                        if error.data.is_null() {
                            error.data =
                                serde_json::json!({"operationId": id, "outcome": "unknown"});
                        }
                    }
                }
            }
            if let Some(error) = outcome.error.take() {
                outcome.error = Some(outcome.enrich(error));
            }
            let _ = result_sender.send(outcome);
            lock(&process.0.state).children.remove(&key);
            let _ = done_sender.send(true);
        });
        Ok(Session {
            messages,
            stop,
            result,
            outcome: None,
        })
    }

    async fn cancel_operation(&self, id: &str) -> Result<(Operation, serde_json::Value)> {
        let args = vec!["update".into(), "cancel".into(), "--".into(), id.into()];
        let mut command = self.command(&args, None)?;
        let mut child = command
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(VoltError::io)?;
        let mut stdout = child
            .stdout
            .take()
            .ok_or_else(|| VoltError::io("missing cleanup stdout"))?
            .take(16 * 1024 * 1024);
        let mut stderr = child
            .stderr
            .take()
            .ok_or_else(|| VoltError::io("missing cleanup stderr"))?;
        let mut output = Vec::new();
        let result = tokio::time::timeout(Duration::from_secs(6), async {
            let mut sink = tokio::io::sink();
            let (_, _, status) = tokio::try_join!(
                stdout.read_to_end(&mut output),
                tokio::io::copy(&mut stderr, &mut sink),
                child.wait()
            )?;
            Ok::<_, std::io::Error>(status.code())
        })
        .await;
        let exit = match result {
            Ok(Ok(exit)) => exit,
            other => {
                let _ = child.kill().await;
                return Err(VoltError::io(format!(
                    "Operation cleanup did not complete: {other:?}"
                )));
            }
        };
        let data = match protocol::envelope(&output, exit, "", false) {
            Ok(data) => data,
            Err(error) if error.data.get("operation").is_some() => error.data,
            Err(error) => return Err(error),
        };
        Ok((
            protocol::operation(protocol::field(&data, "operation")?)?,
            data,
        ))
    }
}

async fn supervise(
    child: &mut Child,
    readers: &mut JoinSet<Result<()>>,
    mut cancel: watch::Receiver<bool>,
    stop: &watch::Sender<bool>,
    deadline: Option<Instant>,
) -> Outcome {
    let completion = async {
        let (status, ()) =
            tokio::try_join!(async { child.wait().await.map_err(VoltError::io) }, async {
                while let Some(result) = readers.join_next().await {
                    result.map_err(VoltError::io)??;
                }
                Ok(())
            })?;
        Ok::<_, VoltError>(status.code())
    };
    let result = tokio::select! {
        result = completion => result,
        _ = cancel.changed() => Err(VoltError::new(ErrorKind::Cancelled, "CANCELLED", "Volt request was cancelled")),
        _ = async { match deadline { Some(end) => tokio::time::sleep_until(end).await, None => std::future::pending::<()>().await } } =>
            Err(VoltError::new(ErrorKind::Timeout, "PROCESS_TIMEOUT", "Volt CLI process exceeded its deadline; submitted work may still finish")),
    };
    match result {
        Ok(exit_code) => Outcome {
            exit_code,
            ..Outcome::default()
        },
        Err(error) => {
            let _ = stop.send(true);
            let status = match child.try_wait() {
                Ok(Some(status)) => Some(status),
                _ => {
                    let _ = child.kill().await;
                    child.try_wait().ok().flatten()
                }
            };
            while readers.join_next().await.is_some() {}
            Outcome {
                error: Some(error),
                exit_code: status.and_then(|v| v.code()),
                ..Outcome::default()
            }
        }
    }
}

async fn read_pipe<R: AsyncRead + Unpin>(
    mut pipe: R,
    sender: mpsc::Sender<Message>,
    mut cancel: watch::Receiver<bool>,
    diagnostics: Arc<Mutex<Vec<u8>>>,
    kind: PipeKind,
) -> Result<()> {
    let mut chunk = [0u8; 8192];
    let mut line = Vec::new();
    let mut oversized = false;
    loop {
        let count = tokio::select! {
            result = pipe.read(&mut chunk) => result.map_err(VoltError::io)?,
            _ = cancel.changed() => return Ok(()),
        };
        if count == 0 {
            return Ok(());
        }
        if let PipeKind::Stderr { progress, active } = &kind {
            {
                let mut bytes = lock(&diagnostics);
                bytes.extend_from_slice(&chunk[..count]);
                let excess = bytes.len().saturating_sub(STDERR_LIMIT);
                bytes.drain(..excess);
            }
            if *progress {
                for byte in &chunk[..count] {
                    if *byte == b'\n' {
                        if !oversized {
                            if let Some(sample) = protocol::progress(&line)? {
                                if sample.kind == "installation_progress" {
                                    // Track IDs while a caller is awaiting its
                                    // callback, so cancellation can still clean up.
                                    *lock(active) = if matches!(
                                        sample.phase.as_deref(),
                                        Some("succeeded" | "failed" | "cancelled")
                                    ) {
                                        None
                                    } else {
                                        sample.id.clone()
                                    };
                                }
                                let message = Message::Progress(sample);
                                tokio::select! { result = sender.send(message) => { if result.is_err() { return Ok(()); } }, _ = cancel.changed() => return Ok(()) }
                            }
                        }
                        line.clear();
                        oversized = false;
                    } else if !oversized {
                        line.push(*byte);
                        if line.len() > STDERR_LIMIT {
                            line.clear();
                            oversized = true;
                        }
                    }
                }
            }
        } else {
            if let PipeKind::Stdout(Some(captured)) = &kind {
                lock(captured).extend_from_slice(&chunk[..count]);
            }
            tokio::select! {
                result = sender.send(Message::Stdout(chunk[..count].to_vec())) => { if result.is_err() { return Ok(()); } },
                _ = cancel.changed() => return Ok(()),
            }
        }
    }
}
