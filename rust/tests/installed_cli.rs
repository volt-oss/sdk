use std::time::Duration;
use volt_sdk::Volt;

#[tokio::test]
#[ignore = "Set VOLT_SDK_TEST_EXECUTABLE to opt into passive installed CLI checks"]
async fn status_uses_isolated_profile_without_starting_service() {
    let executable = std::env::var_os("VOLT_SDK_TEST_EXECUTABLE")
        .expect("Set VOLT_SDK_TEST_EXECUTABLE to the installed CLI");
    let directory = tempfile::tempdir().unwrap();
    let profile = directory.path().join("isolated profile ♥");
    let volt = Volt::builder()
        .executable(executable)
        .timeout(Duration::from_secs(2))
        .process_timeout(Duration::from_secs(10))
        .env("VOLT_HOME", profile.as_os_str())
        .env(
            "VOLT_ROBLOX_VERSIONS",
            directory.path().join("versions").as_os_str(),
        )
        .build()
        .unwrap();
    let (status, service) =
        tokio::try_join!(volt.status(), async { volt.service().status().await }).unwrap();
    assert!(!status.version.is_empty());
    assert_eq!(status.service.state, "stopped");
    assert!(status.client_count.is_none());
    assert_eq!(status.paths.data, profile);
    assert_eq!(service.state, "stopped");
    assert!(service.info.is_none());
    volt.close().await.unwrap();
    assert!(!profile.exists());
}
