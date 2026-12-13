# Volt Rust SDK

The official Tokio-based wrapper for the Volt CLI. Requires Rust 1.85+ and an
installed Volt desktop package, which includes the CLI. It shares the desktop's
authentication, accounts, settings, and service.

## Install

From your application's directory:

```console
cargo add volt-cli-sdk
cargo add tokio --features macros,rt-multi-thread
```

The package is named `volt-cli-sdk`; its Rust imports use `volt_sdk`.

For a local checkout, use `cargo add volt-cli-sdk --path ../sdk/rust`.
Released versions can also be used directly from the GitHub mirror:

```toml
[dependencies]
volt-cli-sdk = { git = "https://github.com/volt-oss/sdk", tag = "v0.2.5" }
tokio = { version = "1", features = ["macros", "rt-multi-thread"] }
```

GitHub releases also include a `.crate` source archive.

## Quickstart

```rust,no_run
use volt_sdk::Volt;

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    let status = volt.status().await?;
    println!("{}: {}", status.version, status.service.state);

    for account in volt.accounts().list().await? {
        println!("{}: {}", account.id, account.connection_status);
    }
    volt.close().await?;
    Ok(())
}
```

Construction is passive. The CLI is found on the first call, using `volt` on PATH
or the executable set through `Volt::builder().executable(...)`. `status()` and
`service().status()` do not start a service. Other commands can start it.

Use a Tokio runtime with I/O and timers enabled. Calls may run concurrently on
one client. `close().await` is idempotent and reaps its CLI children; it leaves
the shared service and games running. Dropping a client, request future, or
subscription signals cleanup. Await `close()` before shutting down the runtime
to wait for that cleanup to finish.

## Workflows

| Resource | Methods |
| --- | --- |
| `Volt` | `status`, `login`, `logout`, `whoami`, `launch`, `relaunch`, `wait`, `run`, `run_file`, `stop`, `stop_and_wait`, `events` |
| `accounts()` | `list`, `get`, `import_data`, `import_file`, `check`, `set`, `remove` |
| `accounts().config()` | `get`, `set`, `import_data`, `import_file`, `export`, `export_file` |
| `clients()` | `list`, `get` |
| `settings()` | `list`, `get`, `set`, `import_data`, `import_file`, `export`, `export_file`, `reset` |
| `logs()` | `list`, `follow` |
| `files()` | `status`, `install`, `uninstall`, `restore` |
| `roblox()` | `status`, `install`, `r#use`, `launch` |
| `service()` | `status`, `start`, `stop` |
| `updates()` | `check`, `apply`, `status`, `cancel`, `rollback`, `wait` |

Use `AccountTargets` for saved accounts, `Targets` for account/client batches,
and `Target` for a single account or client. Empty selections fail before the
CLI starts. `All` is explicit: run selects connected clients; launch and stop
follow the CLI's saved-account behavior. Batch actions always return `BatchResult`.

`run` sends source through stdin; `run_file` leaves reading and relative path
resolution to the CLI. Delivery confirms submission, not script completion.
Launch with `LaunchOptions { wait: true, ..Default::default() }` to wait for a
connection. A timeout does not undo an accepted launch.

Use `volt.stop_and_wait(Targets::Accounts(vec!["account-id".into()])).await?`
before cleanup or maintenance. This requires a CLI/service version that supports
`stop --wait`. It waits for the selected processes to exit and their Volt
connections to clear, with the CLI `timeout` bounding each target. `stop()` keeps
its immediate behavior. A timeout does not undo termination. Other Roblox
processes can still block maintenance.

`login(Some(Credentials::new(username, password)))` sends the password only
through stdin. `login(None)` supports no-auth CLI builds. Import methods accept
original UTF-8 text; settings/configuration also accept a `JsonObject`. JSON
values keep their types. Configuration reads redact secrets unless
`ConfigOptions { include_secrets: true }` is explicit. `settings().reset(true)`
supplies reset confirmation. Platform support and domain validation come from
the installed CLI.

## Streams and progress

```rust,no_run
use volt_sdk::{LogOptions, StreamEvent, Target, Volt};

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    let mut logs = volt.logs().follow(
        Target::Account("account-id".into()),
        LogOptions { tail: 0 },
    )?;
    while let Some(record) = logs.next().await {
        match record? {
            StreamEvent::Log(entry) => println!("{}", entry.content),
            other => println!("{other:?}"),
        }
    }
    logs.close().await?;
    volt.close().await?;
    Ok(())
}
```

Factories are lazy. Both subscriptions implement `futures_core::Stream` and
provide `next().await`. Complete messages, refresh/truncation notifications,
and unknown event payloads are preserved. Dropping a pending `next()` future
leaves the subscription available; dropping the subscription cancels it.

Installation methods and `updates().apply()` also provide `_with_progress`
variants. Their async callback receives `ProgressEvent`, returns `Result<()>`,
and is awaited in order. Keep callback work brief and use async I/O so other
requests can keep running. For example:

```rust,no_run
use volt_sdk::Volt;

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    let operation = volt.files().install_with_progress(|sample| async move {
        println!("{:?}%", sample.percent);
        Ok(())
    }).await?;
    println!("{}", operation.phase);
    volt.close().await?;
    Ok(())
}
```

Updates use `UpdateTarget::{App, Files, Roblox, All}`. Check returns
`UpdateCheckResult`; apply returns `UpdateResult`, distinguishing operations,
already-current checks, and all-target batches. App updates close the desktop
and stop its service. Pass a saved `Operation` to status/wait/rollback to retain
the helper executable needed while the main CLI is replaced. An operation
status read can succeed while its recorded phase is `failed`; inspect
`success()`, `finished()`, and `error`.

## Timeouts and errors

The builder's `timeout(Duration)` controls CLI requests and preserves the CLI
default when unset. `process_timeout(Duration)` optionally bounds each child;
subscriptions otherwise have no overall deadline. `WaitOptions` separately
controls update polling, defaulting to ten minutes with a 500 ms interval.
Polling cancellation and polling deadlines leave the operation running.

Interrupted maintenance attempts cancellation after observing a valid active
operation ID. Cleanup is bounded to six seconds and can extend the time before
an SDK deadline returns. Before an ID is observed, the outcome can be unknown.
Commands are never automatically replayed.

`VoltError` retains `kind`, `code`, `message`, `data`, `result`, `exit_code`, and
diagnostic `stderr`. Typed `ErrorResult` values preserve authentication state,
successful and failed batch targets, import counts, or operation state.
Unfamiliar status strings and CLI codes remain available unchanged.

## Development

Run from this directory:

```console
cargo fmt --all -- --check
rustfmt --check --edition 2024 tests/support/fake_cli.rs
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
```

Tests compile their own native CLI fixture and use isolated temporary files.
They need Rust, not Python or a Volt installation. To opt into passive installed
CLI checks, set `VOLT_SDK_TEST_EXECUTABLE`, then run
`cargo test --test installed_cli -- --ignored`. Those checks use isolated profiles
and never start a service.
