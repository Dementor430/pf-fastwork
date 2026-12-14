use aws_lc_sys::{SHA1, SHA256, SHA256_TransformBlocks};

use crate::adapters::HashBackend;
use crate::ports::{
    Sha1Digest, Sha1OneShot, Sha256Compression, Sha256Digest, Sha256OneShot, Sha256Words,
};

pub struct AwsLc;

pub const BACKEND: HashBackend = HashBackend {
    name: "aws-lc",
    sha256_compression: &AwsLc,
    sha256: &AwsLc,
    sha1: &AwsLc,
};

impl Sha256Compression for AwsLc {
    unsafe fn compress_raw(&self, words: &mut Sha256Words, blocks: *const u8, block_count: usize) {
        unsafe { SHA256_TransformBlocks(words.as_mut_ptr(), blocks, block_count) }
    }
}

impl Sha256OneShot for AwsLc {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha256Digest {
        let mut digest = Sha256Digest::default();
        unsafe { SHA256(data, length, digest.as_mut_ptr()) };
        digest
    }
}

impl Sha1OneShot for AwsLc {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha1Digest {
        let mut digest = Sha1Digest::default();
        unsafe { SHA1(data, length, digest.as_mut_ptr()) };
        digest
    }
}
