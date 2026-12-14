use crate::foreign_bytes::ForeignBytes;

pub const SHA256_BLOCK_BYTES: usize = 64;

pub type Sha256Words = [u32; 8];
pub type Sha256Digest = [u8; 32];
pub type Sha1Digest = [u8; 20];

pub trait Sha256Compression: Sync {
    fn compress(&self, words: &mut Sha256Words, whole_blocks: ForeignBytes<'_>);
}

pub trait Sha256OneShot: Sync {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha256Digest;

    fn digest(&self, data: &[u8]) -> Sha256Digest {
        self.digest_foreign(ForeignBytes::from_slice(data))
    }
}

pub trait Sha1Stream: Send {
    fn update_foreign(&mut self, data: ForeignBytes<'_>);

    fn update(&mut self, data: &[u8]) {
        self.update_foreign(ForeignBytes::from_slice(data))
    }

    fn finish(self: Box<Self>) -> Sha1Digest;
}

pub trait Sha1Streaming: Sync {
    fn begin(&self) -> Box<dyn Sha1Stream>;
}

pub type Task = Box<dyn FnOnce() + Send + 'static>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Lane {
    WholeFile,
    V1Pieces,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ExecutorClosed;

pub trait Executor: Send + Sync {
    fn run_in_any_order(&self, task: Task) -> Result<(), ExecutorClosed>;

    fn run_in_order(&self, lane: Lane, task: Task) -> Result<(), ExecutorClosed>;
}

pub trait Sha1OneShot: Sync {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha1Digest;

    fn digest(&self, data: &[u8]) -> Sha1Digest {
        self.digest_foreign(ForeignBytes::from_slice(data))
    }
}
