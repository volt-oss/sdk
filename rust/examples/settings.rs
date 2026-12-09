use volt_sdk::{ConfigOptions, Volt};

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    for setting in volt.settings().list().await? {
        println!("{} = {}", setting.key, setting.value);
    }
    let configuration = volt
        .accounts()
        .config()
        .export(ConfigOptions::default())
        .await?;
    println!(
        "Configuration: {}",
        serde_json::Value::Object(configuration)
    );
    volt.close().await
}
