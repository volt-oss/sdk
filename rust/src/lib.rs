#![doc = include_str!("../README.md")]

mod arguments;
mod client;
mod error;
mod executable;
mod process;
mod protocol;
pub mod resources;
mod stream;
mod types;

pub use arguments::{AccountTargets, Credentials, Document, Target, Targets};
pub use client::{Volt, VoltBuilder};
pub use error::{ErrorKind, ErrorResult, Result, VoltError};
pub use stream::EventStream;
pub use types::*;
