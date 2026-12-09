use crate::{
    ErrorKind, Result, StreamEvent, VoltError,
    process::{CommandMode, Message, Process, Session},
    protocol,
};
use futures_core::Stream;
use std::{
    pin::Pin,
    task::{Context, Poll},
};

/// Lazy subscription to log records or public events.
///
/// Dropping the subscription requests cleanup. Await `close()` to wait for it.
/// Cancelling a pending `next()` leaves the subscription available to read again.
pub struct EventStream {
    process: Process,
    args: Option<Vec<String>>,
    session: Option<Session>,
    buffered: Vec<u8>,
    error: Option<VoltError>,
    eof: bool,
    closed: bool,
}

impl EventStream {
    pub(crate) fn new(process: Process, args: Vec<String>) -> Result<Self> {
        process.ensure_open()?;
        Ok(Self {
            process,
            args: Some(args),
            session: None,
            buffered: Vec::new(),
            error: None,
            eof: false,
            closed: false,
        })
    }
    pub async fn next(&mut self) -> Option<Result<StreamEvent>> {
        std::future::poll_fn(|cx| Pin::new(&mut *self).poll_next(cx)).await
    }
    /// Stop this subscription, leaving the client and shared service running.
    pub async fn close(&mut self) -> Result<()> {
        self.closed = true;
        self.args = None;
        if let Some(session) = &mut self.session {
            session.cancel();
            session.finish().await;
        }
        self.session = None;
        self.buffered.clear();
        Ok(())
    }
}

impl Stream for EventStream {
    type Item = Result<StreamEvent>;
    fn poll_next(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Self::Item>> {
        let this = &mut *self;
        if this.closed {
            return Poll::Ready(None);
        }
        if let Some(args) = this.args.take() {
            match this
                .process
                .start(args, None, CommandMode::Request, None, None)
            {
                Ok(session) => this.session = Some(session),
                Err(error) => {
                    this.closed = true;
                    return Poll::Ready(Some(Err(error)));
                }
            }
        }
        let Some(session) = &mut this.session else {
            this.closed = true;
            return Poll::Ready(None);
        };
        loop {
            if this.error.is_none() {
                this.error = session.completed_error();
            }
            if this.error.is_some() || this.eof {
                let outcome = match session.poll_finish(cx) {
                    Poll::Pending => return Poll::Pending,
                    Poll::Ready(outcome) => outcome,
                };
                this.closed = true;
                if let Some(error) = this.error.take() {
                    return Poll::Ready(Some(Err(outcome.enrich(error))));
                }
                if let Some(error) = outcome.error {
                    return Poll::Ready(Some(Err(error)));
                }
                if outcome.exit_code != Some(0) {
                    let kind = protocol::kind("", outcome.exit_code);
                    let mut error = VoltError::new(
                        if kind == ErrorKind::Other {
                            ErrorKind::CliExecution
                        } else {
                            kind
                        },
                        "CLI_EXITED",
                        "Volt subscription exited without a final error record",
                    );
                    error.exit_code = outcome.exit_code;
                    error.stderr = outcome.stderr.into();
                    return Poll::Ready(Some(Err(error)));
                }
                return Poll::Ready(None);
            }
            if let Some(end) = this.buffered.iter().position(|v| *v == b'\n') {
                let line: Vec<_> = this.buffered.drain(..=end).collect();
                match protocol::envelope(&line, None, "", true).and_then(protocol::event) {
                    Ok(event) => return Poll::Ready(Some(Ok(event))),
                    Err(error) => {
                        this.error = Some(error);
                        session.cancel();
                        continue;
                    }
                }
            }
            match session.messages.poll_recv(cx) {
                Poll::Pending => return Poll::Pending,
                Poll::Ready(Some(Message::Stdout(bytes))) => this.buffered.extend(bytes),
                Poll::Ready(Some(Message::Progress(_))) => {}
                Poll::Ready(None) => {
                    this.eof = true;
                    if !this.buffered.is_empty() {
                        this.error = Some(VoltError::protocol(
                            "Volt stream ended with an incomplete record",
                        ));
                    }
                }
            }
        }
    }
}
