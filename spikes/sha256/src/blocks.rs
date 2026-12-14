use std::marker::PhantomData;
use std::ptr;

use crate::{
    BLOCK_BYTES, Checkpoint, INITIAL_WORDS, ResumableSha256, StateError, decode_checkpoint,
    encode_checkpoint,
};

pub trait BlockFunction: Send + Sync + 'static {
    const NAME: &'static str;

    unsafe fn compress(words: &mut [u32; 8], blocks: *const u8, count: usize);
}

pub struct BlockHasher<F: BlockFunction> {
    words: [u32; 8],
    bytes: u64,
    pending: [u8; BLOCK_BYTES],
    pending_bytes: usize,
    function: PhantomData<F>,
}

impl<F: BlockFunction> Clone for BlockHasher<F> {
    fn clone(&self) -> Self {
        Self {
            words: self.words,
            bytes: self.bytes,
            pending: self.pending,
            pending_bytes: self.pending_bytes,
            function: PhantomData,
        }
    }
}

impl<F: BlockFunction> BlockHasher<F> {
    fn from_state(words: [u32; 8], bytes: u64) -> Self {
        Self {
            words,
            bytes,
            pending: [0; BLOCK_BYTES],
            pending_bytes: 0,
            function: PhantomData,
        }
    }
}

impl<F: BlockFunction> ResumableSha256 for BlockHasher<F> {
    const NAME: &'static str = F::NAME;

    fn new() -> Self {
        Self::from_state(INITIAL_WORDS, 0)
    }

    unsafe fn update_raw(&mut self, mut data: *const u8, mut length: usize) {
        self.bytes += length as u64;
        unsafe {
            if self.pending_bytes > 0 {
                let take = (BLOCK_BYTES - self.pending_bytes).min(length);
                ptr::copy_nonoverlapping(
                    data,
                    self.pending.as_mut_ptr().add(self.pending_bytes),
                    take,
                );
                self.pending_bytes += take;
                data = data.add(take);
                length -= take;
                if self.pending_bytes < BLOCK_BYTES {
                    return;
                }
                F::compress(&mut self.words, self.pending.as_ptr(), 1);
                self.pending_bytes = 0;
            }
            let blocks = length / BLOCK_BYTES;
            if blocks > 0 {
                F::compress(&mut self.words, data, blocks);
            }
            let tail = length % BLOCK_BYTES;
            ptr::copy_nonoverlapping(
                data.add(blocks * BLOCK_BYTES),
                self.pending.as_mut_ptr(),
                tail,
            );
            self.pending_bytes = tail;
        }
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        encode_checkpoint(self.bytes * 8, &self.words)
    }

    fn restore(checkpoint: &Checkpoint, expected_bytes: u64) -> Result<Self, StateError> {
        let words = decode_checkpoint(checkpoint, expected_bytes)?;
        Ok(Self::from_state(words, expected_bytes))
    }

    fn finalize(mut self) -> [u8; 32] {
        let mut padding = [0u8; 2 * BLOCK_BYTES];
        padding[..self.pending_bytes].copy_from_slice(&self.pending[..self.pending_bytes]);
        padding[self.pending_bytes] = 0x80;
        let padded = if self.pending_bytes < BLOCK_BYTES - 8 {
            BLOCK_BYTES
        } else {
            2 * BLOCK_BYTES
        };
        padding[padded - 8..padded].copy_from_slice(&(self.bytes * 8).to_be_bytes());
        unsafe {
            F::compress(&mut self.words, padding.as_ptr(), padded / BLOCK_BYTES);
        }
        let mut digest = [0u8; 32];
        for (target, word) in digest.chunks_exact_mut(4).zip(self.words) {
            target.copy_from_slice(&word.to_be_bytes());
        }
        digest
    }
}
