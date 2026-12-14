use crate::foreign_bytes::ForeignBytes;
use crate::ports::Sha256Digest;
use crate::resumable_sha256::{ResumableSha256, STATE_BYTES};

const BYTES_BETWEEN_STOP_CHECKS: u64 = 1 << 20;

pub struct WholeFile {
    hasher: ResumableSha256,
    piece_length: u64,
}

impl WholeFile {
    pub fn new(hasher: ResumableSha256, piece_length: u64) -> Self {
        Self {
            hasher,
            piece_length,
        }
    }

    pub fn absorb(
        &mut self,
        data: ForeignBytes<'_>,
        keep_going: &dyn Fn() -> bool,
        at_piece_boundary: &mut dyn FnMut(u64, [u8; STATE_BYTES]),
    ) {
        let mut rest = data;
        while !rest.is_empty() && keep_going() {
            let offset = self.hasher.byte_count();
            let up_to_boundary = self.piece_length - offset % self.piece_length;
            let take = up_to_boundary
                .min(BYTES_BETWEEN_STOP_CHECKS)
                .min(rest.len() as u64);
            let (chunk, remaining) = rest.split_at(take as usize);
            self.hasher.update_foreign(chunk);
            rest = remaining;
            if take == up_to_boundary
                && let Ok(state) = self.hasher.state()
            {
                at_piece_boundary(self.hasher.byte_count() / self.piece_length, state);
            }
        }
    }

    pub fn digest(&self) -> Sha256Digest {
        self.hasher.digest()
    }
}
