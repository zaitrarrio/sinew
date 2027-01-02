//! Sinew core: asset + identity + controls + time -> geometry.
//!
//! No GPU, clock, thread or I/O. Results are bit-identical on every target (ADR-001).
#![forbid(unsafe_code)]

pub mod asset;
pub mod body;
pub mod build;
mod cloth;
pub mod control;
pub mod hair;
pub mod head;
pub mod live;
pub mod math;
pub mod muscles;
pub mod prop;
pub mod sim;

/// Everything that can go wrong while loading an asset, scene or control message.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error(pub String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for Error {}

pub(crate) fn err<T>(message: impl Into<String>) -> Result<T, Error> {
    Err(Error(message.into()))
}
