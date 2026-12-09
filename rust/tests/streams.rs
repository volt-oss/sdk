mod support;
use serde_json::json;
use std::{sync::Arc, time::Duration};
use support::*;
use volt_sdk::*;

#[tokio::test]
async fn factories_are_lazy_and_closing_unstarted_stream_never_spawns() {
    let cli = Cli::new();
    let volt = cli.client();
    let mut events = volt.events().unwrap();
    let mut logs = volt
        .logs()
        .follow(Target::Account("a".into()), LogOptions { tail: 0 })
        .unwrap();
    assert_eq!(cli.count(), 0);
    events.close().await.unwrap();
    assert!(events.next().await.is_none());
    assert_eq!(cli.count(), 0);
    volt.close().await.unwrap();
    assert_eq!(
        logs.next().await.unwrap().unwrap_err().kind,
        ErrorKind::Closed
    );
}

#[tokio::test]
async fn follows_yield_before_child_exits_and_close_reaps() {
    let cli = Cli::new();
    cli.raw(
        b"",
        0,
        b"",
        0,
        &[(0, "stdout", event("refresh")), (10_000, "stdout", vec![])],
    );
    let volt = cli.client();
    let mut stream = volt
        .logs()
        .follow(Target::Account("a".into()), LogOptions { tail: 0 })
        .unwrap();
    assert!(
        matches!(stream.next().await.unwrap().unwrap(),StreamEvent::Event(event) if event.kind=="refresh")
    );
    assert_eq!(
        cli.command(0),
        ["logs", "--account=a", "--tail=0", "--follow"]
    );
    stream.close().await.unwrap();
    assert!(stream.next().await.is_none());
    cli.assert_reaped(0);
}

#[tokio::test]
async fn fragmented_unicode_large_records_and_future_events_are_preserved() {
    let cli = Cli::new();
    let text = "message ♥\n".repeat(30_000);
    let mut log=serde_json::to_vec(&success(json!({"type":"log","timestampMs":1,"clientId":"c","accountId":null,"severity":"info","content":text}))).unwrap();
    log.push(b'\n');
    let split = log.iter().position(|v| *v == 0xe2).unwrap() + 1;
    let mut unknown = serde_json::to_vec(&success(
        json!({"type":"future_notice","timestampMs":"unfamiliar","nested":{"keep":true}}),
    ))
    .unwrap();
    unknown.push(b'\n');
    cli.raw(
        &unknown,
        0,
        b"",
        0,
        &[
            (0, "stdout", log[..split].to_vec()),
            (10, "stdout", log[split..].to_vec()),
        ],
    );
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    match stream.next().await.unwrap().unwrap() {
        StreamEvent::Log(log) => assert_eq!(log.content, text),
        other => panic!("{other:?}"),
    }
    match stream.next().await.unwrap().unwrap() {
        StreamEvent::Unknown(event) => {
            assert!(event.timestamp_ms.is_none());
            assert_eq!(event.data["nested"]["keep"], true);
        }
        other => panic!("{other:?}"),
    }
    assert!(stream.next().await.is_none());
    assert!(stream.next().await.is_none());
}

#[tokio::test]
async fn snapshots_auth_and_installation_notifications_are_typed() {
    let cli = Cli::new();
    let snapshot = success(
        json!({"type":"snapshot","timestampMs":1,"accounts":load("accounts")["data"]["accounts"],"clients":load("clients")["data"]["clients"],"settings":{},"configuration":{},"auth":load("auth")["data"]}),
    );
    let values = [
        snapshot,
        success(json!({"type":"auth_changed","timestampMs":2,"auth":load("auth")["data"]})),
        success(
            json!({"type":"installation_changed","timestampMs":3,"id":"operation-1","phase":"running","progress":{"percent":null}}),
        ),
    ];
    let bytes = values
        .iter()
        .flat_map(|value| {
            let mut v = serde_json::to_vec(value).unwrap();
            v.push(b'\n');
            v
        })
        .collect::<Vec<_>>();
    cli.raw(&bytes, 0, b"", 0, &[]);
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    assert!(
        matches!(stream.next().await.unwrap().unwrap(),StreamEvent::Snapshot(snapshot) if !snapshot.accounts.is_empty())
    );
    assert!(
        matches!(stream.next().await.unwrap().unwrap(),StreamEvent::Event(event) if event.auth.is_some())
    );
    assert!(
        matches!(stream.next().await.unwrap().unwrap(),StreamEvent::Event(event) if event.progress.as_ref().unwrap().percent.is_none())
    );
    assert!(stream.next().await.is_none());
}

#[tokio::test]
async fn notifications_are_not_filtered_out() {
    let cli = Cli::new();
    let kinds = [
        "accounts_changed",
        "clients_changed",
        "settings_changed",
        "logs_changed",
        "logs_cleared",
        "logs_truncated",
        "updates_changed",
        "refresh",
        "stopping",
    ];
    cli.raw(
        &kinds
            .iter()
            .flat_map(|kind| event(kind))
            .collect::<Vec<_>>(),
        0,
        b"",
        0,
        &[],
    );
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    for kind in kinds {
        assert!(
            matches!(stream.next().await.unwrap().unwrap(),StreamEvent::Event(event) if event.kind==kind)
        );
    }
    assert!(stream.next().await.is_none());
}

#[tokio::test]
async fn stderr_is_drained_and_bounded_and_does_not_pollute_stream() {
    let cli = Cli::new();
    cli.raw(&event("refresh"), 7, &vec![b'x'; 1_000_000], 0, &[]);
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    assert!(stream.next().await.unwrap().is_ok());
    let error = stream.next().await.unwrap().unwrap_err();
    assert_eq!(error.exit_code, Some(7));
    assert_eq!(error.stderr.len(), 65_536);
}

#[tokio::test]
async fn broken_records_preserve_diagnostics_and_reap_child() {
    for bytes in [b"not json\n".as_slice(),b"\xff\n",b"{\"schemaVersion\":1",b"{\"schemaVersion\":1,\"ok\":true,\"data\":{\"type\":\"refresh\",\"timestampMs\":1},\"error\":null}"] {
        let cli=Cli::new();
        cli.raw(bytes,0,b"diagnostic",0,&[]);
        let volt=cli.client();
        let mut stream=volt.events().unwrap();
        let error=stream.next().await.unwrap().unwrap_err();
        assert_eq!(error.kind,ErrorKind::Protocol);
        assert_eq!(error.stderr.as_ref(),"diagnostic");
        volt.close().await.unwrap();
        cli.assert_reaped(0);
    }
}

#[tokio::test]
async fn final_error_keeps_public_code_and_known_result() {
    let cli = Cli::new();
    let mut bytes =
        serde_json::to_vec(&failure("PARTIAL_FAILURE", load("batch")["data"].clone())).unwrap();
    bytes.push(b'\n');
    cli.raw(&bytes, 6, b"diagnostic", 0, &[]);
    let volt = cli.client();
    let error = volt.events().unwrap().next().await.unwrap().unwrap_err();
    assert_eq!(error.kind, ErrorKind::PartialFailure);
    assert!(matches!(
        error.result.as_deref(),
        Some(ErrorResult::Batch(_))
    ));
    assert_eq!(error.stderr.as_ref(), "diagnostic");
    volt.close().await.unwrap();
}

#[tokio::test]
async fn cancelling_next_keeps_subscription_usable_and_drop_closes_it() {
    let cli = Cli::new();
    cli.raw(
        b"",
        0,
        b"",
        0,
        &[
            (500, "stdout", event("refresh")),
            (10_000, "stdout", vec![]),
        ],
    );
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    assert!(
        tokio::time::timeout(Duration::from_millis(100), stream.next())
            .await
            .is_err()
    );
    assert!(stream.next().await.unwrap().is_ok());
    drop(stream);
    volt.close().await.unwrap();
    cli.assert_reaped(0);
}

#[tokio::test]
async fn full_queue_can_be_closed_without_leaking_tasks() {
    let cli = Cli::new();
    cli.raw(&event("refresh").repeat(100_000), 0, b"", 0, &[]);
    let volt = cli.client();
    let mut stream = volt.events().unwrap();
    assert!(stream.next().await.unwrap().is_ok());
    tokio::time::sleep(Duration::from_millis(50)).await;
    tokio::time::timeout(Duration::from_secs(3), stream.close())
        .await
        .unwrap()
        .unwrap();
    cli.assert_reaped(0);
}

#[tokio::test]
async fn process_deadline_expires_idle_subscription_without_consumption() {
    let cli = Cli::new();
    cli.raw(
        b"",
        0,
        b"",
        0,
        &[(0, "stdout", event("refresh")), (10_000, "stdout", vec![])],
    );
    let volt = cli
        .builder()
        .process_timeout(Duration::from_millis(800))
        .build()
        .unwrap();
    let mut stream = volt.events().unwrap();
    assert!(stream.next().await.unwrap().is_ok());
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert_eq!(
        stream.next().await.unwrap().unwrap_err().code,
        "PROCESS_TIMEOUT"
    );
    cli.assert_reaped(0);
}

#[tokio::test]
async fn client_close_releases_multiple_subscriptions_and_pending_reader() {
    let cli = Cli::new();
    cli.raw(
        b"",
        0,
        b"",
        0,
        &[(0, "stdout", event("refresh")), (10_000, "stdout", vec![])],
    );
    let volt = Arc::new(cli.client());
    let mut first = volt.events().unwrap();
    let mut second = volt.events().unwrap();
    first.next().await.unwrap().unwrap();
    second.next().await.unwrap().unwrap();
    let pending = tokio::spawn(async move { first.next().await });
    volt.close().await.unwrap();
    assert!(pending.await.unwrap().unwrap().is_err());
    assert!(second.next().await.unwrap().is_err());
    second.close().await.unwrap();
    cli.assert_reaped(0);
    cli.assert_reaped(1);
}

#[tokio::test]
async fn stream_trait_works_with_standard_combinators() {
    use futures_util::StreamExt;
    let cli = Cli::new();
    cli.raw(&event("refresh"), 0, b"", 0, &[]);
    let volt = cli.client();
    let records: Vec<_> = volt.events().unwrap().collect().await;
    assert_eq!(records.len(), 1);
    assert!(records[0].is_ok());
}
