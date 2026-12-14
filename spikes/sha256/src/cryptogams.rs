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

type Sha1BlockFunction = unsafe extern "C" fn(*mut u32, *const u8, usize);

unsafe extern "C" {
    static mut pf_spike_openssl_ia32cap: [u32; 4];
    static mut pf_spike_dotasm_ia32cap: [u32; 4];
    fn pf_spike_openssl_sha256_block(words: *mut u32, data: *const u8, blocks: usize);
    fn pf_spike_openssl_sha1_block(words: *mut u32, data: *const u8, blocks: usize);
    fn pf_spike_dotasm_sha256_block(words: *mut u32, data: *const u8, blocks: usize);
    fn pf_spike_dotasm_sha1_block(words: *mut u32, data: *const u8, blocks: usize);
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CodePath {
    Detected,
    ShaExtension,
    Avx2,
    Avx,
    Ssse3,
    Scalar,
}

fn flag(present: bool, bit: u32) -> u32 {
    if present { bit } else { 0 }
}

fn is_intel() -> bool {
    let vendor = __cpuid(0);
    (vendor.ebx, vendor.edx, vendor.ecx) == (0x756e6547, 0x49656e69, 0x6c65746e)
}

fn has_ssse3() -> bool {
    is_x86_feature_detected!("ssse3")
}

fn has_avx() -> bool {
    has_ssse3() && is_x86_feature_detected!("avx")
}

fn has_avx2() -> bool {
    has_avx()
        && is_x86_feature_detected!("avx2")
        && is_x86_feature_detected!("bmi1")
        && is_x86_feature_detected!("bmi2")
}

fn has_sha_extension() -> bool {
    has_ssse3() && is_x86_feature_detected!("sha")
}

fn capabilities(path: CodePath) -> [u32; 4] {
    match path {
        CodePath::Detected => [
            flag(is_intel(), INTEL_CPU),
            flag(has_ssse3(), SSSE3) | flag(has_avx(), AVX),
            flag(has_avx2(), BMI1 | AVX2 | BMI2) | flag(has_sha_extension(), SHA),
            0,
        ],
        CodePath::ShaExtension => [INTEL_CPU, SSSE3 | AVX, SHA, 0],
        CodePath::Avx2 => [INTEL_CPU, SSSE3 | AVX, BMI1 | AVX2 | BMI2, 0],
        CodePath::Avx => [INTEL_CPU, SSSE3 | AVX, 0, 0],
        CodePath::Ssse3 => [0, SSSE3, 0, 0],
        CodePath::Scalar => [0; 4],
    }
}

fn publish(capabilities: [u32; 4]) {
    unsafe {
        (&raw mut pf_spike_openssl_ia32cap).write(capabilities);
        (&raw mut pf_spike_dotasm_ia32cap).write(capabilities);
    }
}

fn detect_cpu() {
    static DETECTED: Once = Once::new();
    DETECTED.call_once(|| publish(capabilities(CodePath::Detected)));
}

pub fn available_code_paths() -> Vec<CodePath> {
    let mut paths = vec![CodePath::Detected];
    if has_sha_extension() {
        paths.push(CodePath::ShaExtension);
    }
    if has_avx2() {
        paths.push(CodePath::Avx2);
    }
    if has_avx() {
        paths.push(CodePath::Avx);
    }
    if has_ssse3() {
        paths.push(CodePath::Ssse3);
    }
    paths.push(CodePath::Scalar);
    paths
}

pub unsafe fn force_code_path(path: CodePath) {
    assert!(
        available_code_paths().contains(&path),
        "{path:?} is not available on this CPU"
    );
    detect_cpu();
    publish(capabilities(path));
}

pub struct CryptogamsBlockFunction;

impl BlockFunction for CryptogamsBlockFunction {
    const NAME: &'static str = "OpenSSL 3.5.9 perlasm sha256_block_data_order";

    unsafe fn compress(words: &mut [u32; 8], blocks: *const u8, count: usize) {
        detect_cpu();
        unsafe {
            pf_spike_openssl_sha256_block(words.as_mut_ptr(), blocks, count);
        }
    }
}

pub type CryptogamsBlocks = BlockHasher<CryptogamsBlockFunction>;

pub struct DotAsmBlockFunction;

impl BlockFunction for DotAsmBlockFunction {
    const NAME: &'static str = "dot-asm/cryptogams 4acc4a3 sha256_block_data_order";

    unsafe fn compress(words: &mut [u32; 8], blocks: *const u8, count: usize) {
        detect_cpu();
        unsafe {
            pf_spike_dotasm_sha256_block(words.as_mut_ptr(), blocks, count);
        }
    }
}

pub type DotAsmBlocks = BlockHasher<DotAsmBlockFunction>;

fn one_shot<H: ResumableSha256>(data: &[u8]) -> [u8; 32] {
    let mut hasher = H::new();
    hasher.update(data);
    hasher.finalize()
}

pub fn cryptogams_sha256(data: &[u8]) -> [u8; 32] {
    one_shot::<CryptogamsBlocks>(data)
}

pub fn dot_asm_sha256(data: &[u8]) -> [u8; 32] {
    one_shot::<DotAsmBlocks>(data)
}

fn sha1_with(block_function: Sha1BlockFunction, data: &[u8]) -> [u8; 20] {
    detect_cpu();
    let mut words = SHA1_INITIAL_WORDS;
    let whole = data.len() - data.len() % BLOCK_BYTES;
    if whole > 0 {
        unsafe {
            block_function(words.as_mut_ptr(), data.as_ptr(), whole / BLOCK_BYTES);
        }
    }
    let tail = &data[whole..];
    let mut padding = [0u8; 2 * BLOCK_BYTES];
    padding[..tail.len()].copy_from_slice(tail);
    padding[tail.len()] = 0x80;
    let padded = if tail.len() < BLOCK_BYTES - 8 {
        BLOCK_BYTES
    } else {
        2 * BLOCK_BYTES
    };
    padding[padded - 8..padded].copy_from_slice(&(data.len() as u64 * 8).to_be_bytes());
    unsafe {
        block_function(words.as_mut_ptr(), padding.as_ptr(), padded / BLOCK_BYTES);
    }
    let mut digest = [0u8; 20];
    for (target, word) in digest.chunks_exact_mut(4).zip(words) {
        target.copy_from_slice(&word.to_be_bytes());
    }
    digest
}

pub fn cryptogams_sha1(data: &[u8]) -> [u8; 20] {
    sha1_with(pf_spike_openssl_sha1_block, data)
}

pub fn dot_asm_sha1(data: &[u8]) -> [u8; 20] {
    sha1_with(pf_spike_dotasm_sha1_block, data)
}
