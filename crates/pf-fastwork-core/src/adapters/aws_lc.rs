use std::mem::MaybeUninit;

use aws_lc_sys::{
    SHA_CTX, SHA1, SHA1_Final, SHA1_Init, SHA1_Update, SHA256, SHA256_TransformBlocks,
};

use crate::adapters::HashBackend;
use crate::foreign_bytes::ForeignBytes;
use crate::ports::{
    SHA256_BLOCK_BYTES, Sha1Digest, Sha1OneShot, Sha1Stream, Sha1Streaming, Sha256Compression,
    Sha256Digest, Sha256OneShot, Sha256Words,
};

pub struct AwsLc;

pub const BACKEND: HashBackend = HashBackend {
    name: "aws-lc",
    sha256_compression: &AwsLc,
    sha256: &AwsLc,
    sha1: &AwsLc,
    sha1_stream: &AwsLc,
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

struct AwsLcSha1(SHA_CTX);

impl Sha1Streaming for AwsLc {
    fn begin(&self) -> Box<dyn Sha1Stream> {
        let mut context = MaybeUninit::<SHA_CTX>::uninit();
        unsafe {
            SHA1_Init(context.as_mut_ptr());
            Box::new(AwsLcSha1(context.assume_init()))
        }
    }
}

impl Sha1Stream for AwsLcSha1 {
    fn update_foreign(&mut self, data: ForeignBytes<'_>) {
        unsafe { SHA1_Update(&mut self.0, data.as_ptr().cast(), data.len()) };
    }

    fn finish(mut self: Box<Self>) -> Sha1Digest {
        let mut digest = Sha1Digest::default();
        unsafe { SHA1_Final(digest.as_mut_ptr(), &mut self.0) };
        digest
    }
}
