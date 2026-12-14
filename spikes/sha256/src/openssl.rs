use std::mem::MaybeUninit;
use std::ptr;

use openssl_sys::{EVP_Q_digest, SHA256_CTX, SHA256_Final, SHA256_Init, SHA256_Update};

use crate::{Checkpoint, ResumableSha256, StateError, decode_checkpoint, encode_checkpoint};

#[derive(Clone)]
pub struct OpenSslContext(SHA256_CTX);

fn initial_context() -> SHA256_CTX {
    let mut context = MaybeUninit::<SHA256_CTX>::zeroed();
    unsafe {
        SHA256_Init(context.as_mut_ptr());
        context.assume_init()
    }
}

impl ResumableSha256 for OpenSslContext {
    const NAME: &'static str = "openssl-sys 0.9.118 SHA256_CTX (deprecated in OpenSSL 3)";

    fn new() -> Self {
        Self(initial_context())
    }

    unsafe fn update_raw(&mut self, data: *const u8, length: usize) {
        unsafe {
            SHA256_Update(&mut self.0, data.cast(), length);
        }
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        if self.0.num != 0 {
            return Err(StateError::NotAtBlockBoundary);
        }
        encode_checkpoint(u64::from(self.0.Nh) << 32 | u64::from(self.0.Nl), &self.0.h)
    }

    fn restore(checkpoint: &Checkpoint, expected_bytes: u64) -> Result<Self, StateError> {
        let words = decode_checkpoint(checkpoint, expected_bytes)?;
        let bits = expected_bytes * 8;
        let mut context = initial_context();
        context.h = words;
        context.Nl = bits as u32;
        context.Nh = (bits >> 32) as u32;
        Ok(Self(context))
    }

    fn finalize(mut self) -> [u8; 32] {
        let mut digest = [0u8; 32];
        unsafe {
            SHA256_Final(digest.as_mut_ptr(), &mut self.0);
        }
        digest
    }
}

pub fn openssl_sha256(data: &[u8]) -> [u8; 32] {
    let mut digest = [0u8; 32];
    unsafe {
        EVP_Q_digest(
            ptr::null_mut(),
            c"SHA256".as_ptr(),
            ptr::null(),
            data.as_ptr().cast(),
            data.len(),
            digest.as_mut_ptr(),
            ptr::null_mut(),
        );
    }
    digest
}

pub fn openssl_sha1(data: &[u8]) -> [u8; 20] {
    let mut digest = [0u8; 20];
    unsafe {
        EVP_Q_digest(
            ptr::null_mut(),
            c"SHA1".as_ptr(),
            ptr::null(),
            data.as_ptr().cast(),
            data.len(),
            digest.as_mut_ptr(),
            ptr::null_mut(),
        );
    }
    digest
}
