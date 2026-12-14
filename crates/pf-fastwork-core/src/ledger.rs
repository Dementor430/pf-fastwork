use std::collections::{BTreeMap, VecDeque};

use crate::merkle::{LEAF_BYTES, ZERO_HASH, merkle_root};
use crate::ports::{Sha1Digest, Sha256Digest, Sha256OneShot};
use crate::resumable_sha256::STATE_BYTES;

pub const V1_HASH_BYTES: usize = 20;
pub const V2_HASH_BYTES: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Committed {
    pub offset: u64,
    pub v1: Vec<u8>,
    pub roots: Vec<u8>,
    pub leaves: Vec<u8>,
    pub sha256_state: [u8; STATE_BYTES],
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Finished {
    pub size: u64,
    pub v1: Vec<u8>,
    pub roots: Vec<u8>,
    pub tail_leaves: Vec<u8>,
    pub leaves: Vec<u8>,
    pub sha256: Sha256Digest,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Incomplete;

pub struct Ledger {
    sha256: &'static dyn Sha256OneShot,
    piece_length: u64,
    leaves_per_piece: usize,
    keep_leaves: bool,
    leaves_out_of_order: BTreeMap<u64, Vec<Sha256Digest>>,
    next_leaf: u64,
    open_piece: Vec<Sha256Digest>,
    roots: Vec<u8>,
    v1: Vec<u8>,
    v1_sealed: bool,
    states_ahead: VecDeque<(u64, [u8; STATE_BYTES])>,
    committed_pieces: u64,
    committed_state: [u8; STATE_BYTES],
    uncollected_leaves: Vec<u8>,
    digest: Option<Sha256Digest>,
}

pub struct Start {
    pub pieces: u64,
    pub sha256_state: [u8; STATE_BYTES],
    pub v1: Vec<u8>,
    pub roots: Vec<u8>,
}

impl Ledger {
    pub fn new(
        sha256: &'static dyn Sha256OneShot,
        piece_length: u64,
        keep_leaves: bool,
        start: Start,
    ) -> Self {
        let leaves_per_piece = (piece_length / LEAF_BYTES as u64) as usize;
        Self {
            sha256,
            piece_length,
            leaves_per_piece,
            keep_leaves,
            leaves_out_of_order: BTreeMap::new(),
            next_leaf: start.pieces * leaves_per_piece as u64,
            open_piece: Vec::new(),
            roots: start.roots,
            v1: start.v1,
            v1_sealed: false,
            states_ahead: VecDeque::new(),
            committed_pieces: start.pieces,
            committed_state: start.sha256_state,
            uncollected_leaves: Vec::new(),
            digest: None,
        }
    }

    pub fn accept_leaves(&mut self, first_leaf: u64, hashes: Vec<Sha256Digest>) {
        self.leaves_out_of_order.insert(first_leaf, hashes);
        while let Some(run) = self.leaves_out_of_order.remove(&self.next_leaf) {
            self.next_leaf += run.len() as u64;
            for leaf in run {
                self.open_piece.push(leaf);
                if self.open_piece.len() == self.leaves_per_piece {
                    self.close_piece();
                }
            }
        }
    }

    fn close_piece(&mut self) {
        let root = merkle_root(&self.open_piece, ZERO_HASH, self.sha256);
        self.roots.extend_from_slice(&root);
        if self.keep_leaves {
            self.uncollected_leaves
                .extend_from_slice(self.open_piece.as_flattened());
        }
        self.open_piece.clear();
    }

    pub fn accept_v1_piece(&mut self, hash: Sha1Digest) {
        self.v1.extend_from_slice(&hash);
    }

    pub fn seal_v1(&mut self) {
        self.v1_sealed = true;
    }

    pub fn accept_state(&mut self, pieces: u64, state: [u8; STATE_BYTES]) {
        self.states_ahead.push_back((pieces, state));
    }

    pub fn accept_digest(&mut self, digest: Sha256Digest) {
        self.digest = Some(digest);
    }

    fn pieces_with_every_hash(&self) -> u64 {
        let reached_by_whole_file = self
            .states_ahead
            .back()
            .map_or(self.committed_pieces, |(pieces, _)| *pieces);
        let with_root = (self.roots.len() / V2_HASH_BYTES) as u64;
        let with_v1 = (self.v1.len() / V1_HASH_BYTES) as u64;
        reached_by_whole_file.min(with_root).min(with_v1)
    }

    pub fn take_committed(&mut self) -> Committed {
        let pieces = self.pieces_with_every_hash().max(self.committed_pieces);
        let (from, to) = (self.committed_pieces as usize, pieces as usize);
        while let Some((reached, state)) = self.states_ahead.front().copied() {
            if reached > pieces {
                break;
            }
            self.committed_state = state;
            self.states_ahead.pop_front();
        }
        let leaf_bytes = if self.keep_leaves {
            (to - from) * self.leaves_per_piece * V2_HASH_BYTES
        } else {
            0
        };
        self.committed_pieces = pieces;
        Committed {
            offset: pieces * self.piece_length,
            v1: self.v1[from * V1_HASH_BYTES..to * V1_HASH_BYTES].to_vec(),
            roots: self.roots[from * V2_HASH_BYTES..to * V2_HASH_BYTES].to_vec(),
            leaves: self.uncollected_leaves.drain(..leaf_bytes).collect(),
            sha256_state: self.committed_state,
        }
    }

    pub fn finish(&mut self, size: u64) -> Result<Finished, Incomplete> {
        let leaves = size.div_ceil(LEAF_BYTES as u64);
        let whole = self.next_leaf == leaves
            && self.leaves_out_of_order.is_empty()
            && self.v1_sealed
            && self.v1.len() as u64 == size.div_ceil(self.piece_length) * V1_HASH_BYTES as u64
            && self.roots.len() as u64
                == leaves / self.leaves_per_piece as u64 * V2_HASH_BYTES as u64;
        let sha256 = self.digest.filter(|_| whole).ok_or(Incomplete)?;
        let tail_leaves = self.open_piece.as_flattened().to_vec();
        let mut leaves = std::mem::take(&mut self.uncollected_leaves);
        if self.keep_leaves {
            leaves.extend_from_slice(&tail_leaves);
        }
        Ok(Finished {
            size,
            v1: std::mem::take(&mut self.v1),
            roots: std::mem::take(&mut self.roots),
            tail_leaves,
            leaves,
            sha256,
        })
    }
}
