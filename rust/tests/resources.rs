mod support;
use serde_json::{Value, json};
use support::*;
use volt_sdk::*;

#[tokio::test]
async fn launch_relaunch_run_and_stop_match_cli_routing() {
    let cli = Cli::new();
    cli.reply(load("batch"));
    let volt = cli.client();
    let result = volt
        .launch(
            AccountTargets::Accounts(vec!["--help".into(), "a ♥".into(), "--help".into()]),
            LaunchOptions {
                place_id: Some("123456".into()),
                private_server: Some("none".into()),
                wait: true,
            },
        )
        .await
        .unwrap();
    assert!(result.success());
    assert_eq!(
        cli.command(0),
        [
            "launch",
            "--wait",
            "--place=123456",
            "--private-server=none",
            "--",
            "--help",
            "a ♥"
        ]
    );
    volt.launch(AccountTargets::All, LaunchOptions::default())
        .await
        .unwrap();
    assert_eq!(cli.command(1), ["launch", "--all"]);
    volt.relaunch("--help", true).await.unwrap();
    assert_eq!(cli.command(2), ["relaunch", "--wait", "--", "--help"]);
    volt.run(
        "print('♥')\n",
        Targets::Clients(vec!["client 1".into(), "client 1".into()]),
    )
    .await
    .unwrap();
    assert_eq!(cli.command(3), ["run", "--stdin", "--client=client 1"]);
    assert_eq!(cli.stdin(3), "print('♥')\n".as_bytes());
    volt.run("source", Targets::Accounts(vec!["a".into()]))
        .await
        .unwrap();
    assert_eq!(cli.command(4), ["run", "--stdin", "--account=a"]);
    volt.run_file("relative ♥/script.luau", Targets::All)
        .await
        .unwrap();
    assert_eq!(
        cli.command(5),
        ["run", "--all", "--", "relative ♥/script.luau"]
    );
    assert!(cli.stdin(5).is_empty());
    volt.stop(Targets::Accounts(vec!["a".into()]))
        .await
        .unwrap();
    volt.stop(Targets::Clients(vec!["c".into()])).await.unwrap();
    volt.stop(Targets::All).await.unwrap();
    assert_eq!(cli.command(6), ["stop", "--", "a"]);
    assert_eq!(cli.command(7), ["stop", "--client=c"]);
    assert_eq!(cli.command(8), ["stop", "--all"]);
}

#[tokio::test]
async fn stop_and_wait_uses_the_native_barrier_for_each_target_selection() {
    let cli = Cli::new();
    cli.reply(load("batch"));
    let volt = cli.client();
    for targets in [
        Targets::Accounts(vec!["--id".into(), "--id".into()]),
        Targets::Clients(vec!["--id".into(), "--id".into()]),
        Targets::All,
    ] {
        assert!(volt.stop_and_wait(targets).await.unwrap().success());
    }
    assert_eq!(cli.command(0), ["stop", "--wait", "--", "--id"]);
    assert_eq!(cli.command(1), ["stop", "--wait", "--client=--id"]);
    assert_eq!(cli.command(2), ["stop", "--wait", "--all"]);
    let error = volt
        .stop_and_wait(Targets::Accounts(vec![]))
        .await
        .unwrap_err();
    assert_eq!(error.kind, ErrorKind::InvalidArgument);
    assert_eq!(cli.count(), 3);
}

#[tokio::test]
async fn stop_wait_timeout_preserves_target_results_without_retrying() {
    let cli = Cli::new();
    cli.raw(
        &serde_json::to_vec(&failure(
            "TIMEOUT",
            json!({"results":[{"success":false,"clientId":"c",
                "error":{"code":"TIMEOUT","message":"Stop was not confirmed"}}]}),
        ))
        .unwrap(),
        5,
        b"",
        0,
        &[],
    );
    let error = cli
        .client()
        .stop_and_wait(Targets::Clients(vec!["c".into()]))
        .await
        .unwrap_err();
    assert_eq!(error.kind, ErrorKind::Timeout);
    assert!(
        matches!(error.result.as_deref(), Some(ErrorResult::Batch(batch))
        if batch.results[0].client_id.as_deref() == Some("c")
        && !batch.results[0].success)
    );
    assert_eq!(cli.count(), 1);
}

#[tokio::test]
async fn wait_does_not_launch_and_requires_an_exact_target() {
    let cli = Cli::new();
    cli.reply(success(
        json!({"status":"connected","accountId":null,"clientId":"c","pid":null}),
    ));
    let volt = cli.client();
    assert_eq!(
        volt.wait(Target::Client("c".into()))
            .await
            .unwrap()
            .client_id,
        "c"
    );
    volt.wait(Target::Account("a".into())).await.unwrap();
    assert_eq!(cli.command(0), ["wait", "--client=c"]);
    assert_eq!(cli.command(1), ["wait", "--", "a"]);
}

#[tokio::test]
async fn account_management_preserves_counts_fields_and_explicit_selection() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(success(json!({"imported":2,"updated":1,"failed":[]})));
    let result = volt
        .accounts()
        .import_data("cookie ♥\nsecond\n")
        .await
        .unwrap();
    assert_eq!(result.imported, 2);
    assert_eq!(cli.command(0), ["accounts", "import", "--stdin"]);
    assert_eq!(cli.stdin(0), "cookie ♥\nsecond\n".as_bytes());
    volt.accounts().import_file("cookies ♥.txt").await.unwrap();
    assert_eq!(
        cli.command(1),
        ["accounts", "import", "--file=cookies ♥.txt"]
    );
    cli.reply(load("batch"));
    volt.accounts().check(AccountTargets::All).await.unwrap();
    volt.accounts()
        .remove(AccountTargets::Accounts(vec!["a".into(), "a".into()]))
        .await
        .unwrap();
    assert_eq!(cli.command(2), ["accounts", "check", "--all"]);
    assert_eq!(cli.command(3), ["accounts", "remove", "--", "a"]);
    cli.reply(success(
        json!({"account":load("accounts")["data"]["accounts"][0]}),
    ));
    volt.accounts()
        .set("a", "autoRelaunch", json!(false))
        .await
        .unwrap();
    assert_eq!(
        cli.command(4),
        ["accounts", "set", "--", "a", "autoRelaunch", "false"]
    );
    volt.accounts()
        .set("a", "private-server", Value::Null)
        .await
        .unwrap();
    assert_eq!(cli.command(5).last().unwrap(), "null");
}

fn changes() -> Value {
    success(
        json!({"changedKeys":["enableMultiInstance"],"relaunchRecommendedKeys":["enableMultiInstance"]}),
    )
}

#[tokio::test]
async fn settings_keep_json_types_patch_keys_and_relaunch_hints() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(load("settings"));
    let settings = volt.settings().list().await.unwrap();
    assert!(settings[1].default.is_null());
    assert!(settings[1].default_note.is_some());
    for value in [
        json!(true),
        json!("false"),
        Value::Null,
        json!([1, "2"]),
        json!({"nested":3}),
    ] {
        cli.reply(success(json!({"key":"exact.key","value":value})));
        assert_eq!(volt.settings().get("exact.key").await.unwrap(), value);
    }
    let index = cli.count();
    cli.reply(changes());
    let change = volt
        .settings()
        .set("monacoColors.editor.background", json!("#123456"))
        .await
        .unwrap();
    assert_eq!(change.changed_keys, ["enableMultiInstance"]);
    assert_eq!(
        cli.command(index),
        [
            "settings",
            "set",
            "--",
            "monacoColors.editor.background",
            "\"#123456\""
        ]
    );
}

#[tokio::test]
async fn settings_import_export_and_reset_delegate_file_and_revision_handling() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(changes());
    let document = "\u{feff}{\"enableMultiInstance\": true}\r\n";
    volt.settings().import_data(document).await.unwrap();
    assert_eq!(cli.stdin(0), document.as_bytes());
    volt.settings()
        .import_data(
            json!({"enableMultiInstance":true})
                .as_object()
                .unwrap()
                .clone(),
        )
        .await
        .unwrap();
    assert_eq!(
        serde_json::from_slice::<Value>(&cli.stdin(1)).unwrap(),
        json!({"enableMultiInstance":true})
    );
    volt.settings()
        .import_file("relative settings.json")
        .await
        .unwrap();
    assert_eq!(
        cli.command(2),
        ["settings", "import", "--file=relative settings.json"]
    );
    cli.reply(load("settings"));
    assert!(
        volt.settings()
            .export()
            .await
            .unwrap()
            .contains_key("enableMultiInstance")
    );
    assert_eq!(cli.command(3), ["settings", "export"]);
    cli.reply(success(json!({"path":"settings.json"})));
    assert!(
        volt.settings()
            .export_file("settings.json")
            .await
            .unwrap()
            .secrets_redacted
            .is_none()
    );
    assert_eq!(
        cli.command(4),
        ["settings", "export", "--file=settings.json"]
    );
    cli.raw(
        &serde_json::to_vec(&failure("CONFIRMATION_REQUIRED", Value::Null)).unwrap(),
        2,
        b"",
        0,
        &[],
    );
    assert_eq!(
        volt.settings().reset(false).await.unwrap_err().code,
        "CONFIRMATION_REQUIRED"
    );
    assert_eq!(cli.command(5), ["settings", "reset"]);
    cli.reply(changes());
    volt.settings().reset(true).await.unwrap();
    assert_eq!(cli.command(6), ["settings", "reset", "--yes"]);
}

#[tokio::test]
async fn stale_writes_and_accepted_launch_timeouts_are_never_retried() {
    let cli = Cli::new();
    let volt = cli.client();
    for resource in ["settings", "configuration"] {
        cli.raw(
            &serde_json::to_vec(&failure("STALE_STATE", json!({"resource":resource}))).unwrap(),
            1,
            b"",
            0,
            &[],
        );
        let error = if resource == "settings" {
            volt.settings().import_data("{}").await.unwrap_err()
        } else {
            volt.accounts()
                .config()
                .import_data("{}")
                .await
                .unwrap_err()
        };
        assert_eq!(error.code, "STALE_STATE");
    }
    cli.raw(
        &serde_json::to_vec(&failure(
            "TIMEOUT",
            json!({"results":[{"success":false,"accountId":"a","outcomeUnknown":true}]}),
        ))
        .unwrap(),
        5,
        b"",
        0,
        &[],
    );
    let error = volt
        .launch(
            AccountTargets::All,
            LaunchOptions {
                wait: true,
                ..Default::default()
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.kind, ErrorKind::Timeout);
    assert!(
        matches!(error.result.as_deref(), Some(ErrorResult::Batch(batch)) if batch.results[0].outcome_unknown == Some(true))
    );
    assert_eq!(cli.count(), 3);
}

#[tokio::test]
async fn configuration_keeps_plain_documents_and_explicit_secret_selection() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(load("configuration"));
    let config = volt
        .accounts()
        .config()
        .get(None, ConfigOptions::default())
        .await
        .unwrap();
    assert_eq!(config["secretsRedacted"], true);
    assert_eq!(cli.command(0), ["accounts", "config", "get"]);
    volt.accounts()
        .config()
        .get(
            None,
            ConfigOptions {
                include_secrets: true,
            },
        )
        .await
        .unwrap();
    assert_eq!(
        cli.command(1),
        ["accounts", "config", "get", "--include-secrets"]
    );
    let object = volt
        .accounts()
        .config()
        .export(ConfigOptions::default())
        .await
        .unwrap();
    assert_eq!(config, Value::Object(object.clone()));
    volt.accounts()
        .config()
        .export(ConfigOptions {
            include_secrets: true,
        })
        .await
        .unwrap();
    assert_eq!(
        cli.command(3),
        ["accounts", "config", "export", "--include-secrets"]
    );
    volt.accounts().config().import_data(object).await.unwrap();
    assert_eq!(cli.command(4), ["accounts", "config", "import", "--stdin"]);
    assert_eq!(
        serde_json::from_slice::<Value>(&cli.stdin(4)).unwrap(),
        config
    );
    volt.accounts()
        .config()
        .import_file("config ♥.json")
        .await
        .unwrap();
    assert_eq!(
        cli.command(5),
        ["accounts", "config", "import", "--file=config ♥.json"]
    );
    volt.accounts()
        .config()
        .set("settings.defaultPlaceId", json!("18446744073709551615"))
        .await
        .unwrap();
    assert_eq!(
        cli.command(6),
        [
            "accounts",
            "config",
            "set",
            "--",
            "settings.defaultPlaceId",
            "\"18446744073709551615\""
        ]
    );
    cli.reply(success(
        json!({"key":"settings.defaultPlaceId","value":"18446744073709551615"}),
    ));
    assert_eq!(
        volt.accounts()
            .config()
            .get(Some("settings.defaultPlaceId"), ConfigOptions::default())
            .await
            .unwrap(),
        "18446744073709551615"
    );
    cli.reply(success(
        json!({"path":"config.json","secretsRedacted":false}),
    ));
    assert_eq!(
        volt.accounts()
            .config()
            .export_file(
                "config.json",
                ConfigOptions {
                    include_secrets: true
                }
            )
            .await
            .unwrap()
            .secrets_redacted,
        Some(false)
    );
    assert_eq!(
        cli.command(8),
        [
            "accounts",
            "config",
            "export",
            "--file=config.json",
            "--include-secrets"
        ]
    );
}

#[tokio::test]
async fn retained_logs_keep_complete_messages_and_unknown_identity() {
    let cli = Cli::new();
    let message = "line ♥\n".repeat(30_000);
    cli.reply(success(json!({"entries":[{"type":"log","timestampMs":1,"clientId":"c","accountId":null,"severity":"info","content":message,"truncated":true}]})));
    let logs = cli
        .client()
        .logs()
        .list(Target::Client("c".into()), LogOptions::default())
        .await
        .unwrap();
    assert_eq!(logs[0].content, message);
    assert!(logs[0].truncated);
    assert!(logs[0].account_id.is_none());
    assert_eq!(cli.command(0), ["logs", "--client=c", "--tail=100"]);
}

#[tokio::test]
async fn retained_logs_reject_other_record_types() {
    let cli = Cli::new();
    cli.reply(success(json!({"entries":[{
        "type":"refresh","timestampMs":1,"clientId":"c","accountId":null,
        "severity":"info","content":"not a log record"
    }]})));
    let error = cli
        .client()
        .logs()
        .list(Target::Client("c".into()), LogOptions::default())
        .await
        .unwrap_err();
    assert_eq!(error.kind, ErrorKind::Protocol);
}

#[tokio::test]
async fn service_lifecycle_has_explicit_shared_state_commands() {
    let cli = Cli::new();
    let volt = cli.client();
    cli.reply(success(json!({"state":"stopped","service":null})));
    assert!(volt.service().status().await.unwrap().info.is_none());
    cli.reply(success(json!({"state":"running","service":{"pid":42}})));
    assert_eq!(volt.service().start().await.unwrap().info.unwrap().pid, 42);
    volt.service().stop(false).await.unwrap();
    volt.service().stop(true).await.unwrap();
    assert_eq!(cli.command(0), ["service"]);
    assert_eq!(cli.command(1), ["service", "start"]);
    assert_eq!(cli.command(2), ["service", "stop"]);
    assert_eq!(cli.command(3), ["service", "stop", "--wait"]);
}
