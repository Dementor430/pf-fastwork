use std::ptr;

use sha1::Sha1;
use sha2::{Digest, Sha256};

use crate::adapters::HashBackend;
use crate::ports::{
    SHA256_BLOCK_BYTES, Sha1Digest, Sha1OneShot, Sha256Compression, Sha256Digest, Sha256OneShot,
    Sha256Words,
};

const COPIED_BLOCKS: usize = 64;
const COPIED_BYTES: usize = COPIED_BLOCKS * SHA256_BLOCK_BYTES;

pub struct RustCrypto;

pub const BACKEND: HashBackend = HashBackend {
    name: "rust-crypto",
    sha256_compression: &RustCrypto,
    sha256: &RustCrypto,
    sha1: &RustCrypto,
};

unsafe fn digest_through_private_copy<D: Digest>(mut data: *const u8, mut length: usize) -> D {
    let mut hasher = D::new();
    let mut copy = [0u8; COPIED_BYTES];
    while length > 0 {
        let take = length.min(COPIED_BYTES);
        unsafe {
            ptr::copy_nonoverlapping(data, copy.as_mut_ptr(), take);
            data = data.add(take);
        }
        hasher.update(&copy[..take]);
        length -= take;
    }
    hasher
}

impl Sha256Compression for RustCrypto {
    unsafe fn compress_raw(
        &self,
        words: &mut Sha256Words,
        mut blocks: *const u8,
        mut block_count: usize,
    ) {
        let mut copy = [[0u8; SHA256_BLOCK_BYTES]; COPIED_BLOCKS];
        while block_count > 0 {
            let take = block_count.min(COPIED_BLOCKS);
            unsafe {
                ptr::copy_nonoverlapping(
                    blocks,
                    copy.as_mut_ptr().cast::<u8>(),
                    take * SHA256_BLOCK_BYTES,
                );
                blocks = blocks.add(take * SHA256_BLOCK_BYTES);
            }
            sha2::block_api::compress256(words, &copy[..take]);
            block_count -= take;
        }
    }
}

impl Sha256OneShot for RustCrypto {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha256Digest {
        unsafe { digest_through_private_copy::<Sha256>(data, length) }
            .finalize()
            .into()
    }

    fn digest(&self, data: &[u8]) -> Sha256Digest {
        Sha256::digest(data).into()
    }
}

impl Sha1OneShot for RustCrypto {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha1Digest {
        unsafe { digest_through_private_copy::<Sha1>(data, length) }
            .finalize()
            .into()
    }

    fn digest(&self, data: &[u8]) -> Sha1Digest {
        Sha1::digest(data).into()
    }
}
