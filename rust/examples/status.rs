use volt_sdk::Volt;

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    let (status, accounts) =
        tokio::try_join!(volt.status(), async { volt.accounts().list().await })?;
    println!("{}: {}", status.version, status.service.state);
    for account in accounts {
        println!("{}: {}", account.id, account.connection_status);
    }
    volt.close().await
}
