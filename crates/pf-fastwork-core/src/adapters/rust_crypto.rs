use sha1::Sha1;
use sha2::{Digest, Sha256};

use crate::adapters::HashBackend;
use crate::foreign_bytes::ForeignBytes;
use crate::ports::{
    SHA256_BLOCK_BYTES, Sha1Digest, Sha1OneShot, Sha1Stream, Sha1Streaming, Sha256Compression,
    Sha256Digest, Sha256OneShot, Sha256Words,
};

const COPIED_BLOCKS: usize = 64;
const COPIED_BYTES: usize = COPIED_BLOCKS * SHA256_BLOCK_BYTES;

pub struct RustCrypto;

pub const BACKEND: HashBackend = HashBackend {
    name: "rust-crypto",
    sha256_compression: &RustCrypto,
    sha256: &RustCrypto,
    sha1: &RustCrypto,
    sha1_stream: &RustCrypto,
};

fn through_private_copies(mut rest: ForeignBytes<'_>, mut consume: impl FnMut(&[u8])) {
    let mut copy = [0u8; COPIED_BYTES];
    while !rest.is_empty() {
        let (chunk, remaining) = rest.split_at(rest.len().min(COPIED_BYTES));
        chunk.copy_to(&mut copy[..chunk.len()]);
        consume(&copy[..chunk.len()]);
        rest = remaining;
    }
}

fn digest_of_private_copies<D: Digest>(data: ForeignBytes<'_>) -> D {
    let mut hasher = D::new();
    through_private_copies(data, |copy| hasher.update(copy));
    hasher
}

impl Sha256Compression for RustCrypto {
    fn compress(&self, words: &mut Sha256Words, whole_blocks: ForeignBytes<'_>) {
        through_private_copies(whole_blocks, |copy| {
            sha2::block_api::compress256(words, copy.as_chunks::<SHA256_BLOCK_BYTES>().0)
        });
    }
}

impl Sha256OneShot for RustCrypto {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha256Digest {
        digest_of_private_copies::<Sha256>(data).finalize().into()
    }

    fn digest(&self, data: &[u8]) -> Sha256Digest {
        Sha256::digest(data).into()
    }
}

impl Sha1OneShot for RustCrypto {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha1Digest {
        digest_of_private_copies::<Sha1>(data).finalize().into()
    }

    fn digest(&self, data: &[u8]) -> Sha1Digest {
        Sha1::digest(data).into()
    }
}

struct RustCryptoSha1(Sha1);

impl Sha1Streaming for RustCrypto {
    fn begin(&self) -> Box<dyn Sha1Stream> {
        Box::new(RustCryptoSha1(Sha1::new()))
    }
}

impl Sha1Stream for RustCryptoSha1 {
    fn update_foreign(&mut self, data: ForeignBytes<'_>) {
        through_private_copies(data, |copy| self.0.update(copy));
    }

    fn update(&mut self, data: &[u8]) {
        self.0.update(data);
    }

    fn finish(self: Box<Self>) -> Sha1Digest {
        self.0.finalize().into()
    }
}
