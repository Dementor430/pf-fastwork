use crate::foreign_bytes::ForeignBytes;
use crate::ports::{Sha1Digest, Sha1Stream, Sha1Streaming};

const BYTES_BETWEEN_STOP_CHECKS: u64 = 1 << 20;
static ZEROS: [u8; 1 << 16] = [0; 1 << 16];

pub struct V1Pieces {
    sha1: &'static dyn Sha1Streaming,
    piece_length: u64,
    filled: u64,
    running: Option<Box<dyn Sha1Stream>>,
}

impl V1Pieces {
    pub fn new(sha1: &'static dyn Sha1Streaming, piece_length: u64) -> Self {
        Self {
            sha1,
            piece_length,
            filled: 0,
            running: None,
        }
    }

    pub fn absorb(
        &mut self,
        data: ForeignBytes<'_>,
        keep_going: &dyn Fn() -> bool,
        piece_hashed: &mut dyn FnMut(Sha1Digest),
    ) {
        let mut rest = data;
        while !rest.is_empty() && keep_going() {
            let take = (self.piece_length - self.filled)
                .min(BYTES_BETWEEN_STOP_CHECKS)
                .min(rest.len() as u64);
            let (chunk, remaining) = rest.split_at(take as usize);
            self.running
                .get_or_insert_with(|| self.sha1.begin())
                .update_foreign(chunk);
            self.filled += take;
            rest = remaining;
            if self.filled == self.piece_length {
                self.filled = 0;
                piece_hashed(self.running.take().unwrap().finish());
            }
        }
    }

    pub fn finish(
        &mut self,
        pad_with_zeros: bool,
        keep_going: &dyn Fn() -> bool,
    ) -> Option<Sha1Digest> {
        let mut running = self.running.take()?;
        let mut missing = if pad_with_zeros {
            self.piece_length - self.filled
        } else {
            0
        };
        while missing > 0 && keep_going() {
            let take = missing.min(ZEROS.len() as u64);
            running.update(&ZEROS[..take as usize]);
            missing -= take;
        }
        self.filled = 0;
        Some(running.finish())
    }
}
