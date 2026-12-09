mod support;
use serde_json::{Value, json};
use std::{sync::Arc, time::Duration};
use support::*;
use volt_sdk::*;

fn operation(phase: &str) -> Value {
    let mut value = load("operation");
    value["data"]["operation"]["id"] = "operation-1".into();
    value["data"]["operation"]["phase"] = phase.into();
    value
}
fn app(phase: &str, helper: Option<&std::path::Path>) -> Value {
    success(
        json!({"operation":{"id":"app-1","target":"app","phase":phase,"statusExecutable":helper.map(|v|v.to_str().unwrap()),"error":if phase=="failed" { Some("Installer failed") } else { None },"errorCode":"INSTALLER_FAILED","rollback":"available"}}),
    )
}
fn app_snapshot(helper: &std::path::Path) -> Operation {
    serde_json::from_value(json!({"id":"app-1","target":"app","phase":"waiting","statusExecutable":helper.to_str().unwrap()})).unwrap()
}

#[tokio::test]
async fn installation_and_roblox_status_preserve_unknown_support() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(load("installation"));
    let status = volt.files().status().await.unwrap();
    assert!(!status.volt.installed);
    assert!(status.volt.file_statuses[1].version.is_none());
    cli.reply(success(json!({"roblox":load("installation")["data"]["installation"]["roblox"],"supported":null,"update":null,"checkError":{"code":"OFFLINE","message":"Unavailable"}})));
    let status = volt.roblox().status().await.unwrap();
    assert!(status.supported.is_none());
    assert_eq!(status.check_error.unwrap().code, "OFFLINE");
    assert_eq!(cli.command(0), ["files"]);
    assert_eq!(cli.command(1), ["roblox"]);
}

#[tokio::test]
async fn every_maintenance_action_returns_typed_operation_and_results() {
    let cli = Cli::new();
    cli.reply(operation("succeeded"));
    let volt = cli.client();
    let result = volt.files().install().await.unwrap();
    assert!(result.success());
    assert_eq!(
        result.result.unwrap().warnings[0].code,
        "STATUS_UNAVAILABLE"
    );
    volt.files().uninstall().await.unwrap();
    volt.files().restore().await.unwrap();
    volt.roblox().install().await.unwrap();
    volt.roblox().r#use("relative ♥/roblox").await.unwrap();
    volt.roblox().launch().await.unwrap();
    assert_eq!(cli.command(0), ["files", "install"]);
    assert_eq!(cli.command(1), ["files", "uninstall"]);
    assert_eq!(cli.command(2), ["files", "restore"]);
    assert_eq!(cli.command(3), ["roblox", "install"]);
    assert_eq!(cli.command(4), ["roblox", "use", "--", "relative ♥/roblox"]);
    assert_eq!(cli.command(5), ["roblox", "launch"]);
    let mut value = operation("succeeded");
    value["data"]["operation"]["result"]["changed"] = false.into();
    cli.reply(value);
    assert!(
        !volt
            .files()
            .restore()
            .await
            .unwrap()
            .result
            .unwrap()
            .changed
    );
}

#[tokio::test]
async fn progress_is_ordered_and_supports_synchronous_work_in_async_callbacks() {
    let cli = Cli::new();
    let steps = [
        (0, "stderr", progress("queued", Value::Null)),
        (0, "stderr", progress("running", json!(25))),
        (0, "stderr", progress("succeeded", json!(100))),
    ];
    cli.raw(
        &serde_json::to_vec(&operation("succeeded")).unwrap(),
        0,
        b"ordinary diagnostic\n",
        0,
        &steps,
    );
    let volt = cli.client();
    let mut values = Vec::new();
    let result = volt
        .files()
        .install_with_progress(|sample| {
            values.push(sample.percent);
            std::future::ready(Ok(()))
        })
        .await
        .unwrap();
    assert!(result.success());
    assert_eq!(values, [None, Some(25), Some(100)]);
}

#[tokio::test]
async fn async_progress_callback_can_issue_another_request() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("succeeded"),
        0,
        &[(0, "stderr", progress("running", json!(25)))],
    );
    cli.sequence(1, load("status"), 0, &[]);
    let volt = cli.client();
    let result = volt
        .files()
        .install_with_progress(|_| async {
            assert_eq!(volt.status().await?.service.state, "stopped");
            Ok(())
        })
        .await
        .unwrap();
    assert!(result.success());
    assert_eq!(cli.command(1), ["status"]);
}

#[tokio::test]
async fn package_progress_keeps_unknown_percent_without_inventing_an_operation_id() {
    let cli = Cli::new();
    let bytes = b"{\"schemaVersion\":1,\"type\":\"package_progress\",\"percent\":null}\n".to_vec();
    cli.raw(
        &serde_json::to_vec(&app("waiting", None)).unwrap(),
        0,
        b"diagnostic\n",
        0,
        &[(0, "stderr", bytes)],
    );
    let mut samples = Vec::new();
    cli.client()
        .updates()
        .apply_with_progress(UpdateTarget::App, |sample| {
            samples.push(sample);
            std::future::ready(Ok(()))
        })
        .await
        .unwrap();
    assert_eq!(samples.len(), 1);
    assert!(samples[0].percent.is_none());
    assert!(samples[0].id.is_none());
}

#[tokio::test]
async fn callback_failure_reaps_child_then_cancels_observed_operation_once() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("running"),
        0,
        &[
            (0, "stderr", progress("running", json!(25))),
            (10_000, "stdout", vec![]),
        ],
    );
    cli.sequence(1, operation("cancelled"), 0, &[]);
    let volt = cli.client();
    let error = volt
        .files()
        .install_with_progress(|_| async {
            Err(VoltError::new(
                ErrorKind::Other,
                "CALLBACK_FAILED",
                "Original callback error",
            ))
        })
        .await
        .unwrap_err();
    assert_eq!(error.code, "CALLBACK_FAILED");
    assert!(
        matches!(error.result.as_deref(),Some(ErrorResult::Operation(operation)) if operation.phase=="cancelled"),
        "{error:?}"
    );
    assert_eq!(cli.command(1), ["update", "cancel", "--", "operation-1"]);
    assert_eq!(cli.count(), 2);
    volt.close().await.unwrap();
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn installation_process_deadline_keeps_cleanup_state_and_original_error() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("running"),
        0,
        &[
            (0, "stderr", progress("running", json!(25))),
            (10_000, "stdout", vec![]),
        ],
    );
    cli.sequence(1, operation("cancelled"), 0, &[]);
    let volt = cli
        .builder()
        .process_timeout(Duration::from_secs(3))
        .build()
        .unwrap();
    let error = volt.files().install().await.unwrap_err();
    assert_eq!(error.code, "PROCESS_TIMEOUT");
    assert!(
        matches!(error.result.as_deref(),Some(ErrorResult::Operation(operation)) if operation.phase=="cancelled"),
        "{error:?}"
    );
    assert_eq!(cli.count(), 2);
    volt.close().await.unwrap();
    cli.assert_reaped(0);
}

#[tokio::test]
async fn dropping_install_future_still_completes_owned_cleanup() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("running"),
        0,
        &[
            (0, "stderr", progress("running", json!(1))),
            (10_000, "stdout", vec![]),
        ],
    );
    cli.sequence(1, operation("cancelled"), 0, &[]);
    let observed = Arc::new(tokio::sync::Notify::new());
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let signal = observed.clone();
    let task = tokio::spawn(async move {
        client
            .files()
            .install_with_progress(move |_| {
                signal.notify_one();
                std::future::pending::<Result<()>>()
            })
            .await
    });
    observed.notified().await;
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    volt.close().await.unwrap();
    assert_eq!(cli.command(1), ["update", "cancel", "--", "operation-1"]);
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn native_install_failure_keeps_operation_without_extra_cancellation() {
    let cli = Cli::new();
    cli.raw(
        &serde_json::to_vec(&failure(
            "INSTALL_FAILED",
            operation("failed")["data"].clone(),
        ))
        .unwrap(),
        1,
        b"",
        0,
        &[(0, "stderr", progress("running", json!(25)))],
    );
    let error = cli.client().files().install().await.unwrap_err();
    assert_eq!(error.code, "INSTALL_FAILED");
    assert!(
        matches!(error.result.as_deref(),Some(ErrorResult::Operation(operation)) if operation.phase=="failed")
    );
    assert_eq!(cli.count(), 1);
}

#[tokio::test]
async fn checks_never_apply_and_app_can_already_be_current() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(success(json!({"check":{"target":"app","updateAvailable":false,"currentVersion":"1.0","version":"1.0","notes":null}})));
    assert!(
        matches!(volt.updates().check(UpdateTarget::App).await.unwrap(),UpdateCheckResult::Single(check) if !check.update_available)
    );
    assert!(matches!(
        volt.updates().apply(UpdateTarget::App).await.unwrap(),
        UpdateResult::UpToDate(_)
    ));
    assert_eq!(cli.command(0), ["update", "--check"]);
    assert_eq!(cli.command(1), ["update"]);
    for target in [UpdateTarget::Files, UpdateTarget::Roblox] {
        let name = if target == UpdateTarget::Files {
            "files"
        } else {
            "roblox"
        };
        cli.reply(success(json!({"check":{"target":name,"details":{"updateAvailable":true,"currentClientVersion":null,"latestVersionHash":"new","extra":"kept"}}})));
        assert!(
            matches!(volt.updates().check(target).await.unwrap(),UpdateCheckResult::Single(check) if check.details["extra"]=="kept")
        );
        assert_eq!(cli.command(cli.count() - 1), ["update", name, "--check"]);
        cli.reply(operation("succeeded"));
        assert!(matches!(
            volt.updates().apply(target).await.unwrap(),
            UpdateResult::Operation(_)
        ));
        assert_eq!(cli.command(cli.count() - 1), ["update", name]);
    }
}

#[tokio::test]
async fn update_all_keeps_order_partial_results_and_dependent_skips() {
    let cli = Cli::new();
    let data = json!({"results":[
        {"target":"roblox","success":true,"status":"updated","data":operation("succeeded")["data"]},
        {"target":"files","success":false,"status":"failed","data":null,"error":{"code":"FAILED","message":"Failed"}},
        {"target":"app","success":false,"status":"skipped","message":"Earlier failure","data":null}
    ]});
    cli.raw(
        &serde_json::to_vec(&failure("PARTIAL_FAILURE", data.clone())).unwrap(),
        6,
        b"",
        0,
        &[],
    );
    let volt = cli.client();
    let error = volt.updates().apply(UpdateTarget::All).await.unwrap_err();
    match error.result.as_deref().unwrap() {
        ErrorResult::Updates(batch) => {
            assert_eq!(
                batch
                    .results
                    .iter()
                    .map(|v| v.target.as_str())
                    .collect::<Vec<_>>(),
                ["roblox", "files", "app"]
            );
            assert!(!batch.success());
            assert!(batch.results[0].operation.is_some());
            assert_eq!(batch.results[2].status, "skipped");
        }
        other => panic!("{other:?}"),
    }
    assert_eq!(cli.command(0), ["update", "all"]);
    cli.reply(success(data));
    assert!(matches!(
        volt.updates().check(UpdateTarget::All).await.unwrap(),
        UpdateCheckResult::All(_)
    ));
    assert!(matches!(
        volt.updates().apply(UpdateTarget::All).await.unwrap(),
        UpdateResult::All(_)
    ));
    assert_eq!(cli.command(1), ["update", "all", "--check"]);
    assert_eq!(cli.command(2), ["update", "all"]);
}

#[tokio::test]
async fn saved_helper_reads_and_waits_when_main_cli_is_missing_and_returns_failed_state() {
    let cli = Cli::new();
    let helper = Cli::new();
    let saved = app_snapshot(&helper.executable);
    helper.sequence(0, app("waiting", Some(&helper.executable)), 0, &[]);
    helper.sequence(1, app("failed", Some(&helper.executable)), 0, &[]);
    std::fs::remove_file(&cli.executable).unwrap();
    let volt = cli.client();
    let result = volt
        .updates()
        .wait(
            &saved,
            WaitOptions {
                poll_interval: Duration::from_millis(1),
                ..Default::default()
            },
        )
        .await
        .unwrap();
    assert!(result.finished());
    assert!(!result.success());
    assert_eq!(result.error.as_ref().unwrap().code, "INSTALLER_FAILED");
    assert_eq!(helper.count(), 2);
    assert_eq!(cli.count(), 0);
    let serialized = serde_json::to_string(&result).unwrap();
    assert_eq!(
        serde_json::from_str::<Operation>(&serialized).unwrap(),
        result
    );
}

#[tokio::test]
async fn missing_helper_falls_back_only_for_status_and_relative_helpers_are_rejected() {
    let cli = Cli::new();
    cli.reply(app("waiting", None));
    let volt = cli.client();
    let saved = app_snapshot(&cli.dir.path().join("missing-helper"));
    volt.updates().status(&saved).await.unwrap();
    assert_eq!(cli.command(0), ["update", "status", "--", "app-1"]);
    assert_eq!(
        volt.updates().cancel(&saved).await.unwrap_err().kind,
        ErrorKind::CliNotFound
    );
    assert_eq!(cli.count(), 1);
    let mut relative = saved;
    relative.status_executable = Some("relative-helper".into());
    assert_eq!(
        volt.updates().status(relative).await.unwrap_err().kind,
        ErrorKind::InvalidArgument
    );
    assert_eq!(cli.count(), 1);
}

#[tokio::test]
async fn rollback_discovers_state_and_uses_saved_helper_without_retrying_failure() {
    let cli = Cli::new();
    let helper = Cli::new();
    cli.reply(app("failed", Some(&helper.executable)));
    helper.reply(app("failed", Some(&helper.executable)));
    let volt = cli.client();
    let result = volt.updates().rollback("app-1").await.unwrap();
    assert_eq!(result.phase, "failed");
    assert_eq!(cli.command(0), ["update", "status", "--", "app-1"]);
    assert_eq!(helper.command(0), ["update", "rollback", "--", "app-1"]);
}

#[tokio::test]
async fn cancellation_can_return_cancelling_and_wait_timeout_does_not_cancel_work() {
    let cli = Cli::new();
    cli.reply(operation("cancelling"));
    let volt = cli.client();
    assert_eq!(
        volt.updates().cancel("operation-1").await.unwrap().phase,
        "cancelling"
    );
    assert_eq!(cli.command(0), ["update", "cancel", "--", "operation-1"]);
    cli.raw(
        &serde_json::to_vec(&operation("running")).unwrap(),
        0,
        b"",
        10_000,
        &[],
    );
    let error = volt
        .updates()
        .wait(
            "operation-1",
            WaitOptions {
                timeout: Some(Duration::from_secs(3)),
                poll_interval: Duration::from_millis(10),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.code, "TIMEOUT");
    assert_eq!(cli.count(), 2);
    assert_eq!(cli.command(1), ["update", "status", "--", "operation-1"]);
    volt.close().await.unwrap();
    cli.assert_reaped(1);
}

#[tokio::test]
async fn cancelling_polling_leaves_underlying_operation_running() {
    let cli = Cli::new();
    cli.raw(b"", 0, b"", 10_000, &[]);
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let task = tokio::spawn(async move {
        client
            .updates()
            .wait("operation-1", WaitOptions::default())
            .await
    });
    cli.started(0).await;
    task.abort();
    let _ = task.await;
    volt.close().await.unwrap();
    assert_eq!(cli.count(), 1);
    assert_eq!(cli.command(0), ["update", "status", "--", "operation-1"]);
    cli.assert_reaped(0);
}

#[tokio::test]
async fn invalid_final_install_response_cancels_known_operation_and_keeps_protocol_error() {
    let cli = Cli::new();
    cli.raw(
        b"not json",
        0,
        b"",
        0,
        &[(0, "stderr", progress("running", json!(10)))],
    );
    cli.sequence(1, operation("cancelled"), 0, &[]);
    let volt = cli.client();
    let error = volt.files().install().await.unwrap_err();
    assert_eq!(error.kind, ErrorKind::Protocol);
    assert!(
        matches!(error.result.as_deref(), Some(ErrorResult::Operation(operation)) if operation.phase == "cancelled")
    );
    assert_eq!(cli.command(1), ["update", "cancel", "--", "operation-1"]);
    volt.close().await.unwrap();
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn cleanup_timeout_is_bounded_and_preserves_the_original_failure() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("running"),
        0,
        &[
            (0, "stderr", progress("running", json!(1))),
            (30_000, "stdout", vec![]),
        ],
    );
    cli.sequence(1, operation("cancelling"), 0, &[(30_000, "stdout", vec![])]);
    let volt = cli.client();
    let error = tokio::time::timeout(
        Duration::from_secs(10),
        volt.files().install_with_progress(|_| async {
            Err(VoltError::new(
                ErrorKind::Other,
                "CALLBACK_FAILED",
                "Keep the original error",
            ))
        }),
    )
    .await
    .unwrap()
    .unwrap_err();
    assert_eq!(error.code, "CALLBACK_FAILED");
    assert_eq!(error.data["operationId"], "operation-1");
    assert_eq!(error.data["outcome"], "unknown");
    volt.close().await.unwrap();
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn panicking_callback_does_not_orphan_installation_cleanup() {
    let cli = Cli::new();
    cli.sequence(
        0,
        operation("running"),
        0,
        &[
            (0, "stderr", progress("running", json!(1))),
            (10_000, "stdout", vec![]),
        ],
    );
    cli.sequence(1, operation("cancelled"), 0, &[]);
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let task = tokio::spawn(async move {
        client
            .files()
            .install_with_progress(|_| async {
                panic!("Callback panic");
                #[allow(unreachable_code)]
                Ok(())
            })
            .await
    });
    assert!(task.await.unwrap_err().is_panic());
    volt.close().await.unwrap();
    assert_eq!(cli.command(1), ["update", "cancel", "--", "operation-1"]);
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn helper_cache_survives_apply_and_switches_to_main_after_success() {
    let cli = Cli::new();
    let helper = Cli::new();
    cli.reply(app("waiting", Some(&helper.executable)));
    helper.reply(app("succeeded", Some(&helper.executable)));
    let volt = cli.client();
    assert!(matches!(
        volt.updates().apply(UpdateTarget::App).await.unwrap(),
        UpdateResult::Operation(_)
    ));
    let moved = cli.executable.with_extension("replaced");
    std::fs::rename(&cli.executable, &moved).unwrap();
    assert!(volt.updates().status("app-1").await.unwrap().success());
    std::fs::rename(moved, &cli.executable).unwrap();
    cli.reply(app("succeeded", Some(&helper.executable)));
    assert!(volt.updates().status("app-1").await.unwrap().success());
    assert_eq!(helper.count(), 1);
    assert_eq!(cli.count(), 2);
}

#[tokio::test]
async fn failed_cleanup_does_not_replace_original_public_error_data() {
    let cli = Cli::new();
    let mut response = operation("running");
    response["schemaVersion"] = 99.into();
    cli.raw(
        &serde_json::to_vec(&response).unwrap(),
        0,
        b"",
        0,
        &[(0, "stderr", progress("running", json!(1)))],
    );
    cli.sequence(1, failure("CANNOT_CANCEL", Value::Null), 1, &[]);
    let volt = cli.client();
    let error = volt.files().install().await.unwrap_err();
    assert_eq!(error.code, "UNSUPPORTED_SCHEMA");
    assert_eq!(error.data, response);
    assert_eq!(cli.count(), 2);
    volt.close().await.unwrap();
}

#[tokio::test]
async fn closing_client_wakes_a_wait_between_polls_without_cancelling_operation() {
    let cli = Cli::new();
    cli.reply(operation("running"));
    let volt = Arc::new(cli.client());
    let client = volt.clone();
    let task = tokio::spawn(async move {
        client
            .updates()
            .wait(
                "operation-1",
                WaitOptions {
                    timeout: None,
                    poll_interval: Duration::from_secs(30),
                },
            )
            .await
    });
    cli.started(0).await;
    tokio::time::sleep(Duration::from_millis(100)).await;
    volt.close().await.unwrap();
    let error = tokio::time::timeout(Duration::from_secs(1), task)
        .await
        .unwrap()
        .unwrap()
        .unwrap_err();
    assert!(matches!(
        error.kind,
        ErrorKind::Closed | ErrorKind::Cancelled
    ));
    assert_eq!(cli.count(), 1);
    assert_eq!(cli.command(0), ["update", "status", "--", "operation-1"]);
    cli.assert_reaped(0);
}

#[tokio::test]
async fn invalid_snapshot_does_not_replace_a_known_update_helper() {
    let cli = Cli::new();
    let helper = Cli::new();
    cli.reply(app("waiting", Some(&helper.executable)));
    helper.reply(app("succeeded", Some(&helper.executable)));
    let volt = cli.client();
    volt.updates().apply(UpdateTarget::App).await.unwrap();

    let invalid = app_snapshot(std::path::Path::new("relative-helper"));
    assert_eq!(
        volt.updates().status(invalid).await.unwrap_err().kind,
        ErrorKind::InvalidArgument
    );

    std::fs::rename(&cli.executable, cli.executable.with_extension("replaced")).unwrap();
    assert!(volt.updates().status("app-1").await.unwrap().success());
    assert_eq!(helper.command(0), ["update", "status", "--", "app-1"]);
}
