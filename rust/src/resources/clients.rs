use crate::{
    Client, Result, Volt,
    arguments::{self, command},
    protocol,
};

/// Client snapshots, including disconnected instances and nullable identities.
pub struct Clients<'a>(pub(crate) &'a Volt);
impl Clients<'_> {
    /// List available clients. This command can start the shared service.
    pub async fn list(&self) -> Result<Vec<Client>> {
        protocol::decode(protocol::field(
            &self.0.request(command(&["clients"]), None).await?,
            "clients",
        )?)
    }
    /// Read one exact client ID; missing clients return a target error.
    pub async fn get(&self, client: &str) -> Result<Client> {
        arguments::id(client)?;
        protocol::decode(protocol::field(
            &self
                .0
                .request(command(&["clients", "--", client]), None)
                .await?,
            "client",
        )?)
    }
}
