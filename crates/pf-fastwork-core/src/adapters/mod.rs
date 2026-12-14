#[cfg(feature = "aws-lc")]
pub mod aws_lc;
pub mod rust_crypto;
pub mod thread_pool;

use crate::ports::{Sha1OneShot, Sha1Streaming, Sha256Compression, Sha256OneShot};

pub struct HashBackend {
    pub name: &'static str,
    pub sha256_compression: &'static dyn Sha256Compression,
    pub sha256: &'static dyn Sha256OneShot,
    pub sha1: &'static dyn Sha1OneShot,
    pub sha1_stream: &'static dyn Sha1Streaming,
}

static BACKENDS_BY_PREFERENCE: &[HashBackend] = &[
    #[cfg(feature = "aws-lc")]
    aws_lc::BACKEND,
    rust_crypto::BACKEND,
];

pub fn available_backends() -> &'static [HashBackend] {
    BACKENDS_BY_PREFERENCE
}

pub fn preferred_backend() -> &'static HashBackend {
    &BACKENDS_BY_PREFERENCE[0]
}

pub fn backend_named(name: &str) -> Option<&'static HashBackend> {
    BACKENDS_BY_PREFERENCE
        .iter()
        .find(|backend| backend.name == name)
}
