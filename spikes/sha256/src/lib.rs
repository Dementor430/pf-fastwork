mod aws_lc;
mod blocks;
mod cryptogams;
mod openssl;
#[cfg(feature = "python")]
mod python;
mod sha2_crate;

pub use aws_lc::{AwsLcBlocks, AwsLcContext, aws_lc_sha1, aws_lc_sha256};
pub use blocks::{BlockFunction, BlockHasher};
pub use cryptogams::{
    CodePath, CryptogamsBlocks, DotAsmBlocks, available_code_paths, cryptogams_sha1,
    cryptogams_sha256, dot_asm_sha1, dot_asm_sha256, force_code_path,
};
pub use openssl::{OpenSslContext, openssl_sha1, openssl_sha256};
pub use sha2_crate::{Sha2Compress, Sha2Serialized};

pub const BLOCK_BYTES: usize = 64;
pub const CHECKPOINT_BYTES: usize = 40;
pub const INITIAL_WORDS: [u32; 8] = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
];

pub type Checkpoint = [u8; CHECKPOINT_BYTES];

#[derive(Debug, PartialEq, Eq)]
pub enum StateError {
    NotAtBlockBoundary,
    InvalidBitCount,
    OffsetMismatch,
}

pub trait ResumableSha256: Clone + Send + Sync + Sized + 'static {
    const NAME: &'static str;

    fn new() -> Self;
    unsafe fn update_raw(&mut self, data: *const u8, length: usize);
    fn checkpoint(&self) -> Result<Checkpoint, StateError>;
    fn restore(checkpoint: &Checkpoint, expected_bytes: u64) -> Result<Self, StateError>;
    fn finalize(self) -> [u8; 32];

    fn update(&mut self, data: &[u8]) {
        unsafe {
            self.update_raw(data.as_ptr(), data.len());
        }
    }
}

pub fn encode_checkpoint(bits: u64, words: &[u32; 8]) -> Result<Checkpoint, StateError> {
    if bits % (BLOCK_BYTES as u64 * 8) != 0 {
        return Err(StateError::NotAtBlockBoundary);
    }
    let mut checkpoint = [0u8; CHECKPOINT_BYTES];
    checkpoint[..8].copy_from_slice(&bits.to_be_bytes());
    for (target, word) in checkpoint[8..].chunks_exact_mut(4).zip(words) {
        target.copy_from_slice(&word.to_be_bytes());
    }
    Ok(checkpoint)
}

pub fn decode_checkpoint(
    checkpoint: &Checkpoint,
    expected_bytes: u64,
) -> Result<[u32; 8], StateError> {
    let bits = u64::from_be_bytes(checkpoint[..8].try_into().unwrap());
    if bits % (BLOCK_BYTES as u64 * 8) != 0 || expected_bytes % BLOCK_BYTES as u64 != 0 {
        return Err(StateError::InvalidBitCount);
    }
    if Some(bits) != expected_bytes.checked_mul(8) {
        return Err(StateError::OffsetMismatch);
    }
    let mut words = [0u32; 8];
    for (word, source) in words.iter_mut().zip(checkpoint[8..].chunks_exact(4)) {
        *word = u32::from_be_bytes(source.try_into().unwrap());
    }
    Ok(words)
}
