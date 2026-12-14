use sha2::digest::common::hazmat::{SerializableState, SerializedState};
use sha2::{Digest, Sha256};

use crate::blocks::{BlockFunction, BlockHasher};
use crate::{
    BLOCK_BYTES, Checkpoint, ResumableSha256, StateError, decode_checkpoint, encode_checkpoint,
};

pub struct Sha2CompressFunction;

impl BlockFunction for Sha2CompressFunction {
    const NAME: &'static str = "sha2 0.11.3 compress256";

    unsafe fn compress(words: &mut [u32; 8], blocks: *const u8, count: usize) {
        let blocks =
            unsafe { std::slice::from_raw_parts(blocks.cast::<[u8; BLOCK_BYTES]>(), count) };
        sha2::block_api::compress256(words, blocks);
    }
}

pub type Sha2Compress = BlockHasher<Sha2CompressFunction>;

const SERIALIZED_WORD_BYTES: usize = 32;
const SERIALIZED_CORE_BYTES: usize = 40;

#[derive(Clone)]
pub struct Sha2Serialized(Sha256);

impl ResumableSha256 for Sha2Serialized {
    const NAME: &'static str = "sha2 0.11.3 serialize";

    fn new() -> Self {
        Self(Sha256::new())
    }

    unsafe fn update_raw(&mut self, data: *const u8, length: usize) {
        self.0
            .update(unsafe { std::slice::from_raw_parts(data, length) });
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        let serialized = self.0.serialize();
        if serialized[SERIALIZED_CORE_BYTES..]
            .iter()
            .any(|&byte| byte != 0)
        {
            return Err(StateError::NotAtBlockBoundary);
        }
        let mut words = [0u32; 8];
        for (word, source) in words
            .iter_mut()
            .zip(serialized[..SERIALIZED_WORD_BYTES].chunks_exact(4))
        {
            *word = u32::from_le_bytes(source.try_into().unwrap());
        }
        let blocks = u64::from_le_bytes(
            serialized[SERIALIZED_WORD_BYTES..SERIALIZED_CORE_BYTES]
                .try_into()
                .unwrap(),
        );
        encode_checkpoint(blocks * BLOCK_BYTES as u64 * 8, &words)
    }

    fn restore(checkpoint: &Checkpoint, expected_bytes: u64) -> Result<Self, StateError> {
        let words = decode_checkpoint(checkpoint, expected_bytes)?;
        let mut serialized = SerializedState::<Sha256>::default();
        for (target, word) in serialized[..SERIALIZED_WORD_BYTES]
            .chunks_exact_mut(4)
            .zip(words)
        {
            target.copy_from_slice(&word.to_le_bytes());
        }
        let blocks = expected_bytes / BLOCK_BYTES as u64;
        serialized[SERIALIZED_WORD_BYTES..SERIALIZED_CORE_BYTES]
            .copy_from_slice(&blocks.to_le_bytes());
        Sha256::deserialize(&serialized)
            .map(Self)
            .map_err(|_| StateError::InvalidBitCount)
    }

    fn finalize(self) -> [u8; 32] {
        self.0.finalize().into()
    }
}
