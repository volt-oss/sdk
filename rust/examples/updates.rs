use volt_sdk::{UpdateResult, UpdateTarget, Volt, WaitOptions};

#[tokio::main]
async fn main() -> volt_sdk::Result<()> {
    let volt = Volt::new();
    println!("{:?}", volt.updates().check(UpdateTarget::All).await?);
    if std::env::args().any(|arg| arg == "--apply") {
        let result = volt
            .updates()
            .apply_with_progress(UpdateTarget::App, |sample| async move {
                println!("{:?}: {:?}%", sample.phase, sample.percent);
                Ok(())
            })
            .await?;
        if let UpdateResult::Operation(operation) = result {
            let final_state = volt
                .updates()
                .wait(*operation, WaitOptions::default())
                .await?;
            println!("{}: {:?}", final_state.phase, final_state.error);
        }
    }
    volt.close().await
}
