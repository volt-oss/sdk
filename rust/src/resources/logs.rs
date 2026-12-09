use crate::{
    EventStream, LogEntry, LogOptions, Result, Target, Volt, VoltError, arguments::command,
    protocol,
};

/// Complete retained log messages and lazy live subscriptions.
pub struct Logs<'a>(pub(crate) &'a Volt);
impl Logs<'_> {
    fn arguments(&self, target: Target, options: LogOptions) -> Result<Vec<String>> {
        if options.tail > 10_000 {
            return Err(VoltError::invalid("Log tail must be between 0 and 10000"));
        }
        let mut args = command(&["logs"]);
        args.extend(target.arguments(false)?);
        args.push(format!("--tail={}", options.tail));
        Ok(args)
    }
    /// Read retained messages for one account or client, including disconnected sessions.
    pub async fn list(&self, target: Target, options: LogOptions) -> Result<Vec<LogEntry>> {
        protocol::logs(
            self.0
                .request(self.arguments(target, options)?, None)
                .await?,
        )
    }
    /// Subscribe lazily to messages and refresh/truncation notifications.
    /// Use `tail: 0` to receive only new output.
    pub fn follow(&self, target: Target, options: LogOptions) -> Result<EventStream> {
        let mut args = self.arguments(target, options)?;
        args.push("--follow".into());
        EventStream::new(self.0.process.clone(), args)
    }
}
