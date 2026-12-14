#![allow(dead_code)]

use std::collections::VecDeque;
use std::sync::Mutex;

use pf_fastwork_core::{
    Executor, ExecutorClosed, ForeignBytes, HashPorts, Lane, SpanBytes, Task, backend_named,
};
use sha1::Sha1;
use sha2::{Digest, Sha256};

pub const LEAF: usize = 16_384;
pub const SMALLEST_PIECE: u64 = 262_144;

pub struct OwnedSpan(pub Vec<u8>);

impl SpanBytes for OwnedSpan {
    fn bytes(&self) -> ForeignBytes<'_> {
        ForeignBytes::from_slice(&self.0)
    }
}

pub fn ports_of(backend: &str) -> HashPorts {
    let backend = backend_named(backend).unwrap();
    HashPorts {
        sha256_compression: backend.sha256_compression,
        sha256: backend.sha256,
        sha1: backend.sha1_stream,
    }
}

pub struct Inline;

impl Executor for Inline {
    fn run_in_any_order(&self, task: Task) -> Result<(), ExecutorClosed> {
        task();
        Ok(())
    }

    fn run_in_order(&self, _lane: Lane, task: Task) -> Result<(), ExecutorClosed> {
        task();
        Ok(())
    }
}

pub struct Randomness(pub u64);

impl Randomness {
    pub fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    pub fn below(&mut self, bound: u64) -> u64 {
        self.next() % bound
    }
}

#[derive(Default)]
struct Held {
    any_order: Vec<Task>,
    whole_file: VecDeque<Task>,
    v1_pieces: VecDeque<Task>,
}

pub struct Reordering {
    held: Mutex<Held>,
    randomness: Mutex<Randomness>,
}

impl Reordering {
    pub fn seeded(seed: u64) -> Self {
        Self {
            held: Mutex::new(Held::default()),
            randomness: Mutex::new(Randomness(seed | 1)),
        }
    }

    pub fn held_tasks(&self) -> usize {
        let held = self.held.lock().unwrap();
        held.any_order.len() + held.whole_file.len() + held.v1_pieces.len()
    }

    fn take_one(&self) -> Option<Task> {
        let mut held = self.held.lock().unwrap();
        let mut randomness = self.randomness.lock().unwrap();
        let total = held.any_order.len() + held.whole_file.len() + held.v1_pieces.len();
        if total == 0 {
            return None;
        }
        loop {
            match randomness.below(3) {
                0 if !held.any_order.is_empty() => {
                    let chosen = randomness.below(held.any_order.len() as u64) as usize;
                    return Some(held.any_order.swap_remove(chosen));
                }
                1 if !held.whole_file.is_empty() => return held.whole_file.pop_front(),
                2 if !held.v1_pieces.is_empty() => return held.v1_pieces.pop_front(),
                _ => {}
            }
        }
    }

    pub fn run_some(&self, count: usize) {
        for _ in 0..count {
            match self.take_one() {
                Some(task) => task(),
                None => return,
            }
        }
    }

    pub fn run_all(&self) {
        while let Some(task) = self.take_one() {
            task();
        }
    }

    pub fn run_lane(&self, lane: Lane) {
        loop {
            let task = {
                let mut held = self.held.lock().unwrap();
                match lane {
                    Lane::WholeFile => held.whole_file.pop_front(),
                    Lane::V1Pieces => held.v1_pieces.pop_front(),
                }
            };
            match task {
                Some(task) => task(),
                None => return,
            }
        }
    }

    pub fn run_any_order_tasks_latest_first(&self) {
        loop {
            let task = self.held.lock().unwrap().any_order.pop();
            match task {
                Some(task) => task(),
                None => return,
            }
        }
    }
}

impl Executor for Reordering {
    fn run_in_any_order(&self, task: Task) -> Result<(), ExecutorClosed> {
        self.held.lock().unwrap().any_order.push(task);
        Ok(())
    }

    fn run_in_order(&self, lane: Lane, task: Task) -> Result<(), ExecutorClosed> {
        let mut held = self.held.lock().unwrap();
        match lane {
            Lane::WholeFile => held.whole_file.push_back(task),
            Lane::V1Pieces => held.v1_pieces.push_back(task),
        }
        Ok(())
    }
}

pub fn reference_merkle_root(leaves: &[[u8; 32]], pad: [u8; 32]) -> [u8; 32] {
    let mut width = 1;
    while width < leaves.len() {
        width *= 2;
    }
    let mut layer = leaves.to_vec();
    while layer.len() < width {
        layer.push(pad);
    }
    while layer.len() > 1 {
        let mut above = Vec::new();
        for pair in layer.chunks(2) {
            let mut hasher = Sha256::new();
            hasher.update(pair[0]);
            hasher.update(pair[1]);
            above.push(hasher.finalize().into());
        }
        layer = above;
    }
    layer[0]
}

#[derive(Debug, PartialEq, Eq)]
pub struct Expected {
    pub size: u64,
    pub v1: Vec<u8>,
    pub roots: Vec<u8>,
    pub tail_leaves: Vec<u8>,
    pub leaves: Vec<u8>,
    pub sha256: [u8; 32],
}

pub fn sequential_reference(data: &[u8], piece_length: u64, pad_last_v1_piece: bool) -> Expected {
    let piece_length = piece_length as usize;
    let mut v1 = Vec::new();
    for piece in data.chunks(piece_length) {
        let mut hasher = Sha1::new();
        hasher.update(piece);
        if pad_last_v1_piece {
            hasher.update(vec![0u8; piece_length - piece.len()]);
        }
        v1.extend_from_slice(&hasher.finalize());
    }
    let leaves: Vec<[u8; 32]> = data
        .chunks(LEAF)
        .map(|leaf| Sha256::digest(leaf).into())
        .collect();
    let leaves_per_piece = piece_length / LEAF;
    let mut roots = Vec::new();
    let mut tail_leaves = Vec::new();
    for piece in leaves.chunks(leaves_per_piece) {
        if piece.len() == leaves_per_piece {
            roots.extend_from_slice(&reference_merkle_root(piece, [0; 32]));
        } else {
            tail_leaves = piece.concat();
        }
    }
    Expected {
        size: data.len() as u64,
        v1,
        roots,
        tail_leaves,
        leaves: leaves.concat(),
        sha256: Sha256::digest(data).into(),
    }
}

pub fn spans_cut_at(data: &[u8], lengths: impl IntoIterator<Item = usize>) -> Vec<OwnedSpan> {
    let mut spans = Vec::new();
    let mut start = 0;
    for length in lengths {
        if start == data.len() {
            break;
        }
        let end = (start + length).min(data.len());
        spans.push(OwnedSpan(data[start..end].to_vec()));
        start = end;
    }
    if start < data.len() {
        spans.push(OwnedSpan(data[start..].to_vec()));
    }
    spans
}

pub fn spans_of(data: &[u8], length: usize) -> Vec<OwnedSpan> {
    data.chunks(length)
        .map(|span| OwnedSpan(span.to_vec()))
        .collect()
}
