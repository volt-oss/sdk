use volt_sdk::{Target, Targets, Volt};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let client = std::env::args()
        .nth(1)
        .ok_or("Usage: run_script <client-id>")?;
    let volt = Volt::new();
    volt.wait(Target::Client(client.clone())).await?;
    let delivery = volt
        .run("print('Hello from Rust')", Targets::Clients(vec![client]))
        .await?;
    println!("Delivered: {}", delivery.success());
    volt.close().await?;
    Ok(())
}
