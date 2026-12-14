use std::mem::MaybeUninit;

use aws_lc_sys::{SHA256_CTX, SHA256_Final, SHA256_Init, SHA256_TransformBlocks, SHA256_Update};

use crate::blocks::{BlockFunction, BlockHasher};
use crate::{BLOCK_BYTES, Checkpoint, ResumableSha256, StateError, decode_checkpoint, encode_checkpoint};

pub struct AwsLcTransformBlocks;

impl BlockFunction for AwsLcTransformBlocks {
    const NAME: &'static str = "aws-lc-sys 0.48.0 SHA256_TransformBlocks";

    fn compress(words: &mut [u32; 8], whole_blocks: &[u8]) {
        unsafe {
            SHA256_TransformBlocks(words.as_mut_ptr(), whole_blocks.as_ptr(), whole_blocks.len() / BLOCK_BYTES);
        }
    }
}

pub type AwsLcBlocks = BlockHasher<AwsLcTransformBlocks>;

#[derive(Clone)]
pub struct AwsLcContext(SHA256_CTX);

fn initial_context() -> SHA256_CTX {
    let mut context = MaybeUninit::<SHA256_CTX>::zeroed();
    unsafe {
        SHA256_Init(context.as_mut_ptr());
        context.assume_init()
    }
}

impl ResumableSha256 for AwsLcContext {
    const NAME: &'static str = "aws-lc-sys 0.48.0 SHA256_CTX";

    fn new() -> Self {
        Self(initial_context())
    }

    fn update(&mut self, data: &[u8]) {
        unsafe {
            SHA256_Update(&mut self.0, data.as_ptr().cast(), data.len());
        }
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        if self.0.num != 0 {
            return Err(StateError::NotAtBlockBoundary);
        }
        encode_checkpoint(u64::from(self.0.Nh) << 32 | u64::from(self.0.Nl), &self.0.h)
    }

    fn restore(checkpoint: &Checkpoint) -> Result<Self, StateError> {
        let (bits, words) = decode_checkpoint(checkpoint)?;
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

pub fn aws_lc_sha256(data: &[u8]) -> [u8; 32] {
    let mut digest = [0u8; 32];
    unsafe {
        aws_lc_sys::SHA256(data.as_ptr(), data.len(), digest.as_mut_ptr());
    }
    digest
}

pub fn aws_lc_sha1(data: &[u8]) -> [u8; 20] {
    let mut digest = [0u8; 20];
    unsafe {
        aws_lc_sys::SHA1(data.as_ptr(), data.len(), digest.as_mut_ptr());
    }
    digest
}
