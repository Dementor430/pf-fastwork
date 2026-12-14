use std::fmt;
use std::ptr;

use crate::ports::{SHA256_BLOCK_BYTES, Sha256Compression, Sha256Digest, Sha256Words};

pub const STATE_BYTES: usize = 40;

const BIT_COUNT_BYTES: usize = 8;
const WORD_BYTES: usize = 4;
const BLOCK_BYTES: u64 = SHA256_BLOCK_BYTES as u64;
const PADDING_MARKER: u8 = 0x80;
const INITIAL_WORDS: Sha256Words = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StateError {
    NotAtBlockBoundary,
    InvalidState,
    OffsetMismatch,
}

impl fmt::Display for StateError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(match self {
            Self::NotAtBlockBoundary => "SHA-256 checkpoint requires a 64-byte boundary",
            Self::InvalidState => "invalid SHA-256 checkpoint",
            Self::OffsetMismatch => "SHA-256 checkpoint length does not match source offset",
        })
    }
}

impl std::error::Error for StateError {}

#[derive(Clone)]
pub struct ResumableSha256 {
    words: Sha256Words,
    byte_count: u64,
    pending: [u8; SHA256_BLOCK_BYTES],
    pending_bytes: usize,
    compression: &'static dyn Sha256Compression,
}

impl ResumableSha256 {
    pub fn new(compression: &'static dyn Sha256Compression) -> Self {
        Self::at_block_boundary(compression, INITIAL_WORDS, 0)
    }

    pub fn restore(
        compression: &'static dyn Sha256Compression,
        state: &[u8],
        expected_bytes: u64,
    ) -> Result<Self, StateError> {
        if state.len() != STATE_BYTES || !expected_bytes.is_multiple_of(BLOCK_BYTES) {
            return Err(StateError::InvalidState);
        }
        let (bit_count, encoded_words) = state.split_at(BIT_COUNT_BYTES);
        let bit_count = u64::from_be_bytes(bit_count.try_into().unwrap());
        if Some(bit_count) != expected_bytes.checked_mul(8) {
            return Err(StateError::OffsetMismatch);
        }
        let mut words = Sha256Words::default();
        for (word, encoded) in words
            .iter_mut()
            .zip(encoded_words.as_chunks::<WORD_BYTES>().0)
        {
            *word = u32::from_be_bytes(*encoded);
        }
        Ok(Self::at_block_boundary(compression, words, expected_bytes))
    }

    fn at_block_boundary(
        compression: &'static dyn Sha256Compression,
        words: Sha256Words,
        byte_count: u64,
    ) -> Self {
        Self {
            words,
            byte_count,
            pending: [0; SHA256_BLOCK_BYTES],
            pending_bytes: 0,
            compression,
        }
    }

    pub fn byte_count(&self) -> u64 {
        self.byte_count
    }

    pub fn update(&mut self, data: &[u8]) {
        unsafe { self.update_raw(data.as_ptr(), data.len()) }
    }

    pub unsafe fn update_raw(&mut self, mut data: *const u8, mut length: usize) {
        if length == 0 {
            return;
        }
        self.byte_count = self.byte_count.wrapping_add(length as u64);
        unsafe {
            if self.pending_bytes > 0 {
                let take = (SHA256_BLOCK_BYTES - self.pending_bytes).min(length);
                ptr::copy_nonoverlapping(
                    data,
                    self.pending.as_mut_ptr().add(self.pending_bytes),
                    take,
                );
                self.pending_bytes += take;
                data = data.add(take);
                length -= take;
                if self.pending_bytes < SHA256_BLOCK_BYTES {
                    return;
                }
                self.compression
                    .compress_raw(&mut self.words, self.pending.as_ptr(), 1);
                self.pending_bytes = 0;
            }
            let whole_blocks = length / SHA256_BLOCK_BYTES;
            if whole_blocks > 0 {
                self.compression
                    .compress_raw(&mut self.words, data, whole_blocks);
            }
            let tail = length % SHA256_BLOCK_BYTES;
            ptr::copy_nonoverlapping(
                data.add(whole_blocks * SHA256_BLOCK_BYTES),
                self.pending.as_mut_ptr(),
                tail,
            );
            self.pending_bytes = tail;
        }
    }

    fn bit_count(&self) -> u64 {
        self.byte_count.wrapping_mul(8)
    }

    pub fn state(&self) -> Result<[u8; STATE_BYTES], StateError> {
        if self.pending_bytes != 0 {
            return Err(StateError::NotAtBlockBoundary);
        }
        let mut state = [0u8; STATE_BYTES];
        let (bit_count, encoded_words) = state.split_at_mut(BIT_COUNT_BYTES);
        bit_count.copy_from_slice(&self.bit_count().to_be_bytes());
        for (encoded, word) in encoded_words
            .as_chunks_mut::<WORD_BYTES>()
            .0
            .iter_mut()
            .zip(self.words)
        {
            *encoded = word.to_be_bytes();
        }
        Ok(state)
    }

    pub fn digest(&self) -> Sha256Digest {
        let mut padding = [0u8; 2 * SHA256_BLOCK_BYTES];
        padding[..self.pending_bytes].copy_from_slice(&self.pending[..self.pending_bytes]);
        padding[self.pending_bytes] = PADDING_MARKER;
        let padded_bytes = if self.pending_bytes < SHA256_BLOCK_BYTES - BIT_COUNT_BYTES {
            SHA256_BLOCK_BYTES
        } else {
            2 * SHA256_BLOCK_BYTES
        };
        padding[padded_bytes - BIT_COUNT_BYTES..padded_bytes]
            .copy_from_slice(&self.bit_count().to_be_bytes());
        let mut words = self.words;
        unsafe {
            self.compression.compress_raw(
                &mut words,
                padding.as_ptr(),
                padded_bytes / SHA256_BLOCK_BYTES,
            );
        }
        let mut digest = Sha256Digest::default();
        for (encoded, word) in digest.as_chunks_mut::<WORD_BYTES>().0.iter_mut().zip(words) {
            *encoded = word.to_be_bytes();
        }
        digest
    }
}
