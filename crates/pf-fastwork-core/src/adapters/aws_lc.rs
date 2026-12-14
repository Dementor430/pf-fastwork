use aws_lc_sys::{SHA1, SHA256, SHA256_TransformBlocks};

use crate::adapters::HashBackend;
use crate::foreign_bytes::ForeignBytes;
use crate::ports::{
    SHA256_BLOCK_BYTES, Sha1Digest, Sha1OneShot, Sha256Compression, Sha256Digest, Sha256OneShot,
    Sha256Words,
};

pub struct AwsLc;

pub const BACKEND: HashBackend = HashBackend {
    name: "aws-lc",
    sha256_compression: &AwsLc,
    sha256: &AwsLc,
    sha1: &AwsLc,
};

impl Sha256Compression for AwsLc {
    fn compress(&self, words: &mut Sha256Words, whole_blocks: ForeignBytes<'_>) {
        unsafe {
            SHA256_TransformBlocks(
                words.as_mut_ptr(),
                whole_blocks.as_ptr(),
                whole_blocks.len() / SHA256_BLOCK_BYTES,
            )
        }
    }
}

impl Sha256OneShot for AwsLc {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha256Digest {
        let mut digest = Sha256Digest::default();
        unsafe { SHA256(data.as_ptr(), data.len(), digest.as_mut_ptr()) };
        digest
    }
}

impl Sha1OneShot for AwsLc {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha1Digest {
        let mut digest = Sha1Digest::default();
        unsafe { SHA1(data.as_ptr(), data.len(), digest.as_mut_ptr()) };
        digest
    }
}
