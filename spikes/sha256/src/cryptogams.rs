use std::arch::x86_64::__cpuid;
use std::sync::Once;

use crate::blocks::{BlockFunction, BlockHasher};
use crate::{BLOCK_BYTES, ResumableSha256};

const INTEL_CPU: u32 = 1 << 30;
const SSSE3: u32 = 1 << 9;
const AVX: u32 = 1 << 28;
const BMI1: u32 = 1 << 3;
const AVX2: u32 = 1 << 5;
const BMI2: u32 = 1 << 8;
const SHA: u32 = 1 << 29;
const SHA1_INITIAL_WORDS: [u32; 5] = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0];

unsafe extern "C" {
    static mut pf_spike_ia32cap: [u32; 4];
    fn pf_spike_sha256_block_data_order(words: *mut u32, data: *const u8, blocks: usize);
    fn pf_spike_sha1_block_data_order(words: *mut u32, data: *const u8, blocks: usize);
}

fn flag(present: bool, bit: u32) -> u32 {
    if present { bit } else { 0 }
}

fn is_intel() -> bool {
    let vendor = __cpuid(0);
    (vendor.ebx, vendor.edx, vendor.ecx) == (0x756e6547, 0x49656e69, 0x6c65746e)
}

fn detect_cpu() {
    static DETECTED: Once = Once::new();
    DETECTED.call_once(|| {
        let capabilities = [
            flag(is_intel(), INTEL_CPU),
            flag(is_x86_feature_detected!("ssse3"), SSSE3) | flag(is_x86_feature_detected!("avx"), AVX),
            flag(is_x86_feature_detected!("bmi1"), BMI1)
                | flag(is_x86_feature_detected!("avx2"), AVX2)
                | flag(is_x86_feature_detected!("bmi2"), BMI2)
                | flag(is_x86_feature_detected!("sha"), SHA),
            0,
        ];
        unsafe {
            (&raw mut pf_spike_ia32cap).write(capabilities);
        }
    });
}

pub struct CryptogamsBlockFunction;

impl BlockFunction for CryptogamsBlockFunction {
    const NAME: &'static str = "OpenSSL 3.5.9 sha256_block_data_order (generated CRYPTOGAMS asm)";

    fn compress(words: &mut [u32; 8], whole_blocks: &[u8]) {
        detect_cpu();
        unsafe {
            pf_spike_sha256_block_data_order(words.as_mut_ptr(), whole_blocks.as_ptr(), whole_blocks.len() / BLOCK_BYTES);
        }
    }
}

pub type CryptogamsBlocks = BlockHasher<CryptogamsBlockFunction>;

pub fn cryptogams_sha256(data: &[u8]) -> [u8; 32] {
    let mut hasher = CryptogamsBlocks::new();
    hasher.update(data);
    hasher.finalize()
}

pub fn cryptogams_sha1(data: &[u8]) -> [u8; 20] {
    detect_cpu();
    let mut words = SHA1_INITIAL_WORDS;
    let compress = |words: &mut [u32; 5], whole_blocks: &[u8]| unsafe {
        pf_spike_sha1_block_data_order(words.as_mut_ptr(), whole_blocks.as_ptr(), whole_blocks.len() / BLOCK_BYTES);
    };
    let whole = data.len() - data.len() % BLOCK_BYTES;
    if whole > 0 {
        compress(&mut words, &data[..whole]);
    }
    let tail = &data[whole..];
    let mut padding = [0u8; 2 * BLOCK_BYTES];
    padding[..tail.len()].copy_from_slice(tail);
    padding[tail.len()] = 0x80;
    let padded = if tail.len() < BLOCK_BYTES - 8 { BLOCK_BYTES } else { 2 * BLOCK_BYTES };
    padding[padded - 8..padded].copy_from_slice(&(data.len() as u64 * 8).to_be_bytes());
    compress(&mut words, &padding[..padded]);
    let mut digest = [0u8; 20];
    for (target, word) in digest.chunks_exact_mut(4).zip(words) {
        target.copy_from_slice(&word.to_be_bytes());
    }
    digest
}
