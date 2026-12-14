pub const SHA256_BLOCK_BYTES: usize = 64;

pub type Sha256Words = [u32; 8];
pub type Sha256Digest = [u8; 32];
pub type Sha1Digest = [u8; 20];

pub trait Sha256Compression: Sync {
    unsafe fn compress_raw(&self, words: &mut Sha256Words, blocks: *const u8, block_count: usize);
}

pub trait Sha256OneShot: Sync {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha256Digest;

    fn digest(&self, data: &[u8]) -> Sha256Digest {
        unsafe { self.digest_raw(data.as_ptr(), data.len()) }
    }
}

pub trait Sha1OneShot: Sync {
    unsafe fn digest_raw(&self, data: *const u8, length: usize) -> Sha1Digest;

    fn digest(&self, data: &[u8]) -> Sha1Digest {
        unsafe { self.digest_raw(data.as_ptr(), data.len()) }
    }
}
