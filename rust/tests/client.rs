mod support;
use std::{fs, sync::Arc, time::Duration};
use support::*;
use volt_sdk::*;

#[test]
fn construction_is_passive_and_options_are_checked() {
    let volt = Volt::builder()
        .executable("missing-volt-sdk-test-executable")
        .build()
        .unwrap();
    drop(volt);
    assert!(Volt::builder().timeout(Duration::ZERO).build().is_err());
    assert!(
        Volt::builder()
            .process_timeout(Duration::ZERO)
            .build()
            .is_err()
    );
    assert!(
        Volt::builder()
            .timeout(Duration::from_secs(86401))
            .build()
            .is_err()
    );
    assert!(
        Volt::builder()
            .cwd("missing-volt-sdk-test-directory")
            .build()
            .is_err()
    );
    assert!(Volt::builder().executable("").build().is_err());
    assert!(
        !format!("{:?}", Credentials::new("user", "secret-password")).contains("secret-password")
    );
}

#[test]
fn runtime_error_is_actionable() {
    use futures_util::FutureExt;
    let cli = Cli::new();
    let error = cli.client().status().now_or_never().unwrap().unwrap_err();
    assert_eq!(error.code, "TOKIO_REQUIRED");
    assert_eq!(cli.count(), 0);
}

#[tokio::test]
async fn missing_explicit_cli_never_falls_back() {
    let cli = Cli::new();
    let volt = Volt::builder()
        .executable(cli.dir.path().join("missing"))
        .build()
        .unwrap();
    assert_eq!(
        volt.status().await.unwrap_err().kind,
        ErrorKind::CliNotFound
    );
    assert_eq!(cli.count(), 0);
}

#[tokio::test]
async fn passive_status_preserves_unknowns_and_exact_options() {
    let cli = Cli::new();
    let volt = cli
        .builder()
        .timeout(Duration::from_micros(1))
        .cwd(cli.dir.path())
        .env("VOLT_SDK_TEST_VARIABLE", "value")
        .build()
        .unwrap();
    let status = volt.status().await.unwrap();
    assert_eq!(status.service.state, "stopped");
    assert!(status.service.info.is_none());
    assert!(status.client_count.is_none());
    assert_eq!(cli.command(0), ["--timeout", "1ms", "status"]);
    assert!(cli.stdin(0).is_empty());
    let cwd = fs::read_to_string(cli.record(0).join("cwd")).unwrap();
    assert_eq!(
        std::path::Path::new(&cwd).canonicalize().unwrap(),
        cli.dir.path().canonicalize().unwrap()
    );
    volt.close().await.unwrap();
}

#[tokio::test]
async fn credentials_use_stdin_and_preserve_spaces() {
    let cli = Cli::new();
    cli.reply(load("auth"));
    let volt = cli.client();
    volt.login(Some(Credentials::new("alice", "  secret ♥  ")))
        .await
        .unwrap();
    assert_eq!(
        cli.command(0),
        ["login", "--username=alice", "--password-stdin"]
    );
    assert_eq!(cli.stdin(0), "  secret ♥  \n".as_bytes());
    for password in ["", "bad\nvalue", "bad\rvalue", "bad\0value"] {
        assert_eq!(
            volt.login(Some(Credentials::new("alice", password)))
                .await
                .unwrap_err()
                .kind,
            ErrorKind::InvalidArgument
        );
    }
    assert_eq!(cli.count(), 1);
    volt.login(None).await.unwrap();
    volt.logout().await.unwrap();
    volt.whoami().await.unwrap();
    assert_eq!(cli.command(1), ["login"]);
    assert_eq!(cli.command(2), ["logout"]);
    assert_eq!(cli.command(3), ["whoami"]);
}

#[tokio::test]
async fn account_and_client_reads_decode_string_ids() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(load("accounts"));
    let accounts = volt.accounts().list().await.unwrap();
    assert!(!accounts.is_empty());
    assert!(!accounts[0].id.is_empty());
    cli.reply(success(
        serde_json::json!({"account": load("accounts")["data"]["accounts"][0]}),
    ));
    assert_eq!(volt.accounts().get("--help ♥").await.unwrap(), accounts[0]);
    assert_eq!(cli.command(1), ["accounts", "--", "--help ♥"]);
    cli.reply(load("clients"));
    let clients = volt.clients().list().await.unwrap();
    cli.reply(success(
        serde_json::json!({"client":load("clients")["data"]["clients"][0]}),
    ));
    assert_eq!(volt.clients().get("import").await.unwrap(), clients[0]);
    assert_eq!(cli.command(3), ["clients", "--", "import"]);
    cli.reply(success(serde_json::json!({"accounts":[],"clients":[]})));
    assert!(volt.accounts().list().await.unwrap().is_empty());
    assert!(volt.clients().list().await.unwrap().is_empty());
}

#[tokio::test]
async fn invalid_selections_never_spawn() {
    let cli = Cli::new();
    let volt = cli.client();
    for id in ["", "  ", "bad\0id"] {
        assert!(volt.accounts().get(id).await.is_err());
        assert!(volt.clients().get(id).await.is_err());
        assert!(volt.wait(Target::Account(id.into())).await.is_err());
    }
    assert!(
        volt.launch(AccountTargets::Accounts(vec![]), LaunchOptions::default())
            .await
            .is_err()
    );
    assert!(volt.run("source", Targets::Clients(vec![])).await.is_err());
    assert!(volt.stop(Targets::Accounts(vec![])).await.is_err());
    assert!(
        volt.logs()
            .follow(Target::Client("c".into()), LogOptions { tail: 10001 })
            .is_err()
    );
    assert!(volt.run_file("", Targets::All).await.is_err());
    assert_eq!(cli.count(), 0);
}

#[tokio::test]
async fn deadline_reaps_child_and_does_not_retry() {
    let cli = Cli::new();
    cli.raw(b"", 0, b"diagnostic", 10_000, &[]);
    let volt = cli
        .builder()
        .process_timeout(Duration::from_millis(800))
        .build()
        .unwrap();
    let error = volt.status().await.unwrap_err();
    assert_eq!(error.code, "PROCESS_TIMEOUT");
    assert_eq!(error.stderr.as_ref(), "diagnostic");
    volt.close().await.unwrap();
    assert_eq!(cli.count(), 1);
    cli.assert_reaped(0);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cancelled_request_leaves_other_calls_and_client_usable() {
    let cli = Cli::new();
    cli.raw(b"", 0, b"", 10_000, &[]);
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let task = tokio::spawn(async move { client.status().await });
    cli.started(0).await;
    cli.reply(load("status"));
    let status = volt.status().await.unwrap();
    assert_eq!(status.service.state, "stopped");
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    volt.close().await.unwrap();
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn close_reaps_pending_request_is_idempotent_and_prevents_reopening() {
    let cli = Cli::new();
    cli.raw(b"", 0, b"", 10_000, &[]);
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let task = tokio::spawn(async move { client.status().await });
    cli.started(0).await;
    volt.close().await.unwrap();
    volt.close().await.unwrap();
    assert_eq!(task.await.unwrap().unwrap_err().kind, ErrorKind::Cancelled);
    assert_eq!(volt.status().await.unwrap_err().kind, ErrorKind::Closed);
    assert!(volt.events().is_err());
    assert_eq!(cli.count(), 1);
    cli.assert_reaped(0);
}

#[tokio::test]
async fn close_and_spawn_race_leaves_no_children() {
    for _ in 0..12 {
        let cli = Cli::new();
        let volt = cli.client();
        let (_status, closed) = tokio::join!(volt.status(), volt.close());
        closed.unwrap();
        if cli.record(0).join("args").exists() {
            cli.assert_reaped(0);
        }
        assert_eq!(volt.status().await.unwrap_err().kind, ErrorKind::Closed);
    }
}

#[cfg(windows)]
#[tokio::test]
async fn native_executable_handles_are_released_after_failure() {
    let cli = Cli::new();
    cli.raw(b"bad response", 1, b"diagnostic", 0, &[]);
    let volt = cli.client();
    assert!(volt.status().await.is_err());
    volt.close().await.unwrap();
    fs::rename(&cli.executable, cli.executable.with_extension("replaced")).unwrap();
}

#[cfg(windows)]
#[tokio::test]
async fn batch_scripts_are_rejected() {
    let error = Volt::builder()
        .executable("unsafe.cmd")
        .build()
        .unwrap()
        .status()
        .await
        .unwrap_err();
    assert_eq!(error.code, "INVALID_EXECUTABLE");
}
