use volt_sdk::{LogOptions, StreamEvent, Target, Volt};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let account = std::env::args()
        .nth(1)
        .ok_or("Usage: follow_logs <account-id>")?;
    let volt = Volt::new();
    let mut logs = volt
        .logs()
        .follow(Target::Account(account), LogOptions::default())?;
    while let Some(record) = logs.next().await {
        match record? {
            StreamEvent::Log(entry) => println!("{}", entry.content),
            event => println!("{event:?}"),
        }
    }
    logs.close().await?;
    volt.close().await?;
    Ok(())
}
