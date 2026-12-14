use std::marker::PhantomData;

use crate::{
    BLOCK_BYTES, Checkpoint, INITIAL_WORDS, ResumableSha256, StateError, decode_checkpoint,
    encode_checkpoint,
};

pub trait BlockFunction: Send + Sync + 'static {
    const NAME: &'static str;

    fn compress(words: &mut [u32; 8], whole_blocks: &[u8]);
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
        Self { words, bytes, pending: [0; BLOCK_BYTES], pending_bytes: 0, function: PhantomData }
    }
}

impl<F: BlockFunction> ResumableSha256 for BlockHasher<F> {
    const NAME: &'static str = F::NAME;

    fn new() -> Self {
        Self::from_state(INITIAL_WORDS, 0)
    }

    fn update(&mut self, mut data: &[u8]) {
        self.bytes += data.len() as u64;
        if self.pending_bytes > 0 {
            let take = (BLOCK_BYTES - self.pending_bytes).min(data.len());
            self.pending[self.pending_bytes..self.pending_bytes + take].copy_from_slice(&data[..take]);
            self.pending_bytes += take;
            data = &data[take..];
            if self.pending_bytes < BLOCK_BYTES {
                return;
            }
            F::compress(&mut self.words, &self.pending);
            self.pending_bytes = 0;
        }
        let whole = data.len() - data.len() % BLOCK_BYTES;
        if whole > 0 {
            F::compress(&mut self.words, &data[..whole]);
        }
        let tail = &data[whole..];
        self.pending[..tail.len()].copy_from_slice(tail);
        self.pending_bytes = tail.len();
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        encode_checkpoint(self.bytes * 8, &self.words)
    }

    fn restore(checkpoint: &Checkpoint) -> Result<Self, StateError> {
        let (bits, words) = decode_checkpoint(checkpoint)?;
        Ok(Self::from_state(words, bits / 8))
    }

    fn finalize(mut self) -> [u8; 32] {
        let mut padding = [0u8; 2 * BLOCK_BYTES];
        padding[..self.pending_bytes].copy_from_slice(&self.pending[..self.pending_bytes]);
        padding[self.pending_bytes] = 0x80;
        let padded = if self.pending_bytes < BLOCK_BYTES - 8 { BLOCK_BYTES } else { 2 * BLOCK_BYTES };
        padding[padded - 8..padded].copy_from_slice(&(self.bytes * 8).to_be_bytes());
        F::compress(&mut self.words, &padding[..padded]);
        let mut digest = [0u8; 32];
        for (target, word) in digest.chunks_exact_mut(4).zip(self.words) {
            target.copy_from_slice(&word.to_be_bytes());
        }
        digest
    }
}
