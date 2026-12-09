mod support;
use serde_json::{Value, json};
use support::*;
use volt_sdk::*;

#[tokio::test]
async fn malformed_output_and_envelope_conflicts_are_rejected() {
    let cli = Cli::new();
    let volt = cli.client();
    for bytes in [b"".as_slice(), b"not json", b"\xff", b"{}\n{}", b"NaN"] {
        cli.raw(bytes, 0, b"diagnostics", 0, &[]);
        let error = volt.status().await.unwrap_err();
        assert_eq!(error.kind, ErrorKind::Protocol);
        assert_eq!(error.stderr.as_ref(), "diagnostics");
        assert_eq!(error.exit_code, Some(0));
    }
    cli.raw(b"unstructured failure", 7, b"diagnostic only", 0, &[]);
    let error = volt.status().await.unwrap_err();
    assert_eq!(error.kind, ErrorKind::CliExecution);
    assert_eq!(error.exit_code, Some(7));
    for (value, exit) in [
        (load("status"), 1),
        (failure("OTHER", Value::Null), 0),
        (json!({"schemaVersion":1,"ok":true,"data":{},"error":{}}), 0),
    ] {
        cli.raw(&serde_json::to_vec(&value).unwrap(), exit, b"", 0, &[]);
        assert_eq!(volt.status().await.unwrap_err().kind, ErrorKind::Protocol);
    }
}

#[tokio::test]
async fn schema_and_required_nullable_fields_are_checked() {
    let cli = Cli::new();
    let volt = cli.client();
    let mut response = load("status");
    response["schemaVersion"] = 99.into();
    cli.reply(response);
    assert_eq!(volt.status().await.unwrap_err().code, "UNSUPPORTED_SCHEMA");
    for key in ["clientCount", "version", "paths", "login"] {
        let mut response = load("status");
        response["data"].as_object_mut().unwrap().remove(key);
        cli.reply(response);
        assert_eq!(
            volt.status().await.unwrap_err().kind,
            ErrorKind::Protocol,
            "{key}"
        );
    }
    let mut response = load("status");
    response["data"]["service"]["state"] = "future-state".into();
    response["data"]["futureField"] = json!({"nested":true});
    cli.reply(response);
    assert_eq!(volt.status().await.unwrap().service.state, "future-state");
}

#[tokio::test]
async fn errors_preserve_codes_diagnostics_and_typed_state() {
    let cli = Cli::new();
    let volt = cli.client();
    for (code, exit, kind) in [
        ("LOGIN_REQUIRED", 3, ErrorKind::Authentication),
        ("SESSION_EXPIRED", 3, ErrorKind::Authentication),
        ("ACCOUNT_NOT_FOUND", 4, ErrorKind::Target),
        ("CLIENT_NOT_READY", 4, ErrorKind::Target),
        ("NO_TARGETS", 4, ErrorKind::Target),
        ("TIMEOUT", 5, ErrorKind::Timeout),
        ("PARTIAL_FAILURE", 6, ErrorKind::PartialFailure),
        ("CANCELLED", 130, ErrorKind::Cancelled),
        ("FUTURE_CODE", 4, ErrorKind::Target),
        ("UNSUPPORTED_PLATFORM", 1, ErrorKind::Other),
    ] {
        let data = load("auth")["data"].clone();
        cli.raw(
            &serde_json::to_vec(&failure(code, data.clone())).unwrap(),
            exit,
            b"private diagnostic",
            0,
            &[],
        );
        let error = volt.whoami().await.unwrap_err();
        assert_eq!(error.kind, kind);
        assert_eq!(error.code, code);
        assert_eq!(error.exit_code, Some(exit as i32));
        assert_eq!(error.data, data);
        assert!(matches!(
            error.result.as_deref(),
            Some(ErrorResult::Auth(_))
        ));
        assert!(!error.to_string().contains("private diagnostic"));
    }
}

#[tokio::test]
async fn malformed_optional_error_state_does_not_replace_original_failure() {
    let cli = Cli::new();
    cli.raw(
        &serde_json::to_vec(&failure("TIMEOUT", json!({"operation":{"id":12}}))).unwrap(),
        5,
        b"",
        0,
        &[],
    );
    let error = cli.client().status().await.unwrap_err();
    assert_eq!(error.kind, ErrorKind::Timeout);
    assert_eq!(error.data["operation"]["id"], 12);
    assert!(error.result.is_none());
}

#[tokio::test]
async fn account_ids_and_nullable_resource_values_are_not_coerced() {
    let cli = Cli::new();
    let volt = cli.client();
    let mut response = load("accounts");
    response["data"]["accounts"][0]["userId"] = "18446744073709551616000".into();
    cli.reply(response.clone());
    assert_eq!(
        volt.accounts().list().await.unwrap()[0].user_id,
        "18446744073709551616000"
    );
    for value in [json!(123), Value::Null, json!(true)] {
        response["data"]["accounts"][0]["userId"] = value;
        cli.reply(response.clone());
        assert_eq!(
            volt.accounts().list().await.unwrap_err().kind,
            ErrorKind::Protocol
        );
    }
}

#[tokio::test]
async fn partial_failure_retains_all_targets_and_import_counts() {
    let cli = Cli::new();
    let volt = cli.client();
    let results = json!({"results":[{"success":true,"clientId":"1","status":"sent"},{"success":false,"clientId":"2","error":{"code":"CLIENT_NOT_READY","message":"Unavailable"}}]});
    cli.raw(
        &serde_json::to_vec(&failure("PARTIAL_FAILURE", results.clone())).unwrap(),
        6,
        b"",
        0,
        &[],
    );
    let error = volt.run("source", Targets::All).await.unwrap_err();
    match error.result.as_deref().unwrap() {
        ErrorResult::Batch(batch) => {
            assert_eq!(batch.results.len(), 2);
            assert!(!batch.success());
            assert!(batch.results[0].success);
        }
        other => panic!("{other:?}"),
    }
    let counts = json!({"imported":1,"updated":0,"failed":[{"line":2,"reason":"Invalid cookie"}]});
    cli.raw(
        &serde_json::to_vec(&failure("PARTIAL_FAILURE", counts)).unwrap(),
        6,
        b"",
        0,
        &[],
    );
    assert!(matches!(
        volt.accounts()
            .import_data("cookies")
            .await
            .unwrap_err()
            .result
            .as_deref(),
        Some(ErrorResult::AccountImport(_))
    ));
}
