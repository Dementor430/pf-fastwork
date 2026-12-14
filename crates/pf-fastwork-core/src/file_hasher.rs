use std::fmt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use crate::foreign_bytes::ForeignBytes;
use crate::ledger::{Committed, Finished, Ledger, Start, V1_HASH_BYTES, V2_HASH_BYTES};
use crate::merkle::LEAF_BYTES;
use crate::ports::{Executor, Lane, Sha1Streaming, Sha256Compression, Sha256OneShot, Task};
use crate::resumable_sha256::{ResumableSha256, STATE_BYTES, StateError};
use crate::v1_pieces::V1Pieces;
use crate::whole_file::WholeFile;

pub const LEAVES_PER_TASK: usize = 64;

pub trait SpanBytes: Send + Sync + 'static {
    fn bytes(&self) -> ForeignBytes<'_>;
}

#[derive(Clone, Copy)]
pub struct HashPorts {
    pub sha256_compression: &'static dyn Sha256Compression,
    pub sha256: &'static dyn Sha256OneShot,
    pub sha1: &'static dyn Sha1Streaming,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Layout {
    pub piece_length: u64,
    pub pad_last_v1_piece: bool,
    pub keep_leaves: bool,
}

#[derive(Debug, Clone, Copy)]
pub struct Resume<'saved> {
    pub offset: u64,
    pub sha256_state: &'saved [u8],
    pub v1: &'saved [u8],
    pub roots: &'saved [u8],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HashingError {
    Closed,
    Finished,
    ExecutorClosed,
    WorkerFailed,
    Incomplete,
    PieceLength,
    ResumeOffset,
    ResumeHashes,
    ResumeState(StateError),
}

impl fmt::Display for HashingError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Closed => formatter.write_str("the file hasher is closed"),
            Self::Finished => formatter.write_str("the file hasher has already finished"),
            Self::ExecutorClosed => formatter.write_str("the hashing pool is closed"),
            Self::WorkerFailed => formatter.write_str("a hashing worker failed"),
            Self::Incomplete => formatter.write_str("hashing ended before every hash arrived"),
            Self::PieceLength => {
                formatter.write_str("the piece length must be a positive multiple of 16384")
            }
            Self::ResumeOffset => {
                formatter.write_str("a file is resumed at a multiple of the piece length")
            }
            Self::ResumeHashes => formatter.write_str(
                "resuming needs one v1 hash and one v2 root per piece before the offset",
            ),
            Self::ResumeState(error) => error.fmt(formatter),
        }
    }
}

impl std::error::Error for HashingError {}

struct Progress {
    ledger: Ledger,
    spans_in_flight: usize,
    tasks_outstanding: usize,
    failure: Option<HashingError>,
}

struct Shared {
    progress: Mutex<Progress>,
    changed: Condvar,
    stopped: AtomicBool,
}

impl Shared {
    fn progress(&self) -> MutexGuard<'_, Progress> {
        self.progress.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn update<T>(&self, change: impl FnOnce(&mut Progress) -> T) -> T {
        let changed = change(&mut self.progress());
        self.changed.notify_all();
        changed
    }

    fn keeps_going(&self) -> bool {
        !self.stopped.load(Ordering::Relaxed)
    }

    fn fail(&self, error: HashingError) -> HashingError {
        self.stopped.store(true, Ordering::Relaxed);
        self.update(|progress| *progress.failure.get_or_insert(error))
    }

    fn wait_until(&self, patience: Duration, reached: impl Fn(&Progress) -> bool) -> bool {
        let deadline = Instant::now().checked_add(patience);
        let mut progress = self.progress();
        loop {
            if reached(&progress) {
                return true;
            }
            let left = deadline.map_or(Duration::MAX, |deadline| {
                deadline.saturating_duration_since(Instant::now())
            });
            if left.is_zero() {
                return false;
            }
            progress = self
                .changed
                .wait_timeout(progress, left.min(Duration::from_secs(3600)))
                .unwrap_or_else(PoisonError::into_inner)
                .0;
        }
    }
}

struct OutstandingTask(Arc<Shared>);

impl OutstandingTask {
    fn of(shared: &Arc<Shared>) -> Self {
        shared.progress().tasks_outstanding += 1;
        Self(shared.clone())
    }
}

impl Drop for OutstandingTask {
    fn drop(&mut self) {
        if std::thread::panicking() {
            self.0.fail(HashingError::WorkerFailed);
        }
        self.0.update(|progress| progress.tasks_outstanding -= 1);
    }
}

struct SpanInFlight<S> {
    span: Option<S>,
    shared: Arc<Shared>,
}

impl<S: SpanBytes> SpanInFlight<S> {
    fn of(span: S, shared: &Arc<Shared>) -> Self {
        shared.progress().spans_in_flight += 1;
        Self {
            span: Some(span),
            shared: shared.clone(),
        }
    }

    fn bytes(&self) -> ForeignBytes<'_> {
        self.span.as_ref().unwrap().bytes()
    }
}

impl<S> Drop for SpanInFlight<S> {
    fn drop(&mut self) {
        self.span.take();
        self.shared.update(|progress| progress.spans_in_flight -= 1);
    }
}

fn locked<T>(lane: &Mutex<T>) -> MutexGuard<'_, T> {
    lane.lock().unwrap_or_else(PoisonError::into_inner)
}

pub struct FileHasher<S: SpanBytes> {
    shared: Arc<Shared>,
    executor: Arc<dyn Executor>,
    ports: HashPorts,
    layout: Layout,
    whole_file: Arc<Mutex<WholeFile>>,
    v1_pieces: Arc<Mutex<V1Pieces>>,
    size: u64,
    next_leaf: u64,
    unfinished_leaf: Vec<u8>,
    sealed: bool,
    spans: std::marker::PhantomData<fn(S)>,
}

impl<S: SpanBytes> FileHasher<S> {
    pub fn new(
        executor: Arc<dyn Executor>,
        ports: HashPorts,
        layout: Layout,
    ) -> Result<Self, HashingError> {
        let fresh = ResumableSha256::new(ports.sha256_compression);
        let start = Start {
            pieces: 0,
            sha256_state: fresh.state().map_err(HashingError::ResumeState)?,
            v1: Vec::new(),
            roots: Vec::new(),
        };
        Self::starting_at(executor, ports, layout, fresh, start)
    }

    pub fn resume(
        executor: Arc<dyn Executor>,
        ports: HashPorts,
        layout: Layout,
        resume: Resume<'_>,
    ) -> Result<Self, HashingError> {
        Self::check_piece_length(layout)?;
        if !resume.offset.is_multiple_of(layout.piece_length) {
            return Err(HashingError::ResumeOffset);
        }
        let pieces = resume.offset / layout.piece_length;
        if resume.v1.len() as u64 != pieces * V1_HASH_BYTES as u64
            || resume.roots.len() as u64 != pieces * V2_HASH_BYTES as u64
        {
            return Err(HashingError::ResumeHashes);
        }
        let restored =
            ResumableSha256::restore(ports.sha256_compression, resume.sha256_state, resume.offset)
                .map_err(HashingError::ResumeState)?;
        let mut sha256_state = [0u8; STATE_BYTES];
        sha256_state.copy_from_slice(resume.sha256_state);
        let start = Start {
            pieces,
            sha256_state,
            v1: resume.v1.to_vec(),
            roots: resume.roots.to_vec(),
        };
        Self::starting_at(executor, ports, layout, restored, start)
    }

    fn check_piece_length(layout: Layout) -> Result<(), HashingError> {
        if layout.piece_length == 0 || !layout.piece_length.is_multiple_of(LEAF_BYTES as u64) {
            return Err(HashingError::PieceLength);
        }
        Ok(())
    }

    fn starting_at(
        executor: Arc<dyn Executor>,
        ports: HashPorts,
        layout: Layout,
        whole_file: ResumableSha256,
        start: Start,
    ) -> Result<Self, HashingError> {
        Self::check_piece_length(layout)?;
        let size = whole_file.byte_count();
        let ledger = Ledger::new(ports.sha256, layout.piece_length, layout.keep_leaves, start);
        Ok(Self {
            shared: Arc::new(Shared {
                progress: Mutex::new(Progress {
                    ledger,
                    spans_in_flight: 0,
                    tasks_outstanding: 0,
                    failure: None,
                }),
                changed: Condvar::new(),
                stopped: AtomicBool::new(false),
            }),
            executor,
            ports,
            layout,
            whole_file: Arc::new(Mutex::new(WholeFile::new(whole_file, layout.piece_length))),
            v1_pieces: Arc::new(Mutex::new(V1Pieces::new(ports.sha1, layout.piece_length))),
            size,
            next_leaf: size / LEAF_BYTES as u64,
            unfinished_leaf: Vec::with_capacity(LEAF_BYTES),
            sealed: false,
            spans: std::marker::PhantomData,
        })
    }

    pub fn size(&self) -> u64 {
        self.size
    }

    pub fn spans_in_flight(&self) -> usize {
        self.shared.progress().spans_in_flight
    }

    fn failure(&self) -> Result<(), HashingError> {
        self.shared.progress().failure.map_or(Ok(()), Err)
    }

    pub fn check_open(&self) -> Result<(), HashingError> {
        self.failure()?;
        if self.sealed {
            return Err(HashingError::Finished);
        }
        Ok(())
    }

    fn submit(
        &self,
        lane: Option<Lane>,
        work: impl FnOnce(&Shared) + Send + 'static,
    ) -> Result<(), HashingError> {
        let outstanding = OutstandingTask::of(&self.shared);
        let task: Task = Box::new(move || {
            let outstanding = outstanding;
            if outstanding.0.keeps_going() {
                work(&outstanding.0);
            }
        });
        let accepted = match lane {
            Some(lane) => self.executor.run_in_order(lane, task),
            None => self.executor.run_in_any_order(task),
        };
        accepted.map_err(|_| self.shared.fail(HashingError::ExecutorClosed))
    }

    pub fn add(&mut self, span: S) -> Result<(), HashingError> {
        self.check_open()?;
        let span = Arc::new(SpanInFlight::of(span, &self.shared));
        let length = span.bytes().len();
        if length == 0 {
            return Ok(());
        }
        self.feed_whole_file(&span)?;
        self.feed_v1_pieces(&span)?;
        self.feed_leaves(&span)?;
        self.size += length as u64;
        Ok(())
    }

    fn feed_whole_file(&self, span: &Arc<SpanInFlight<S>>) -> Result<(), HashingError> {
        let (whole_file, span) = (self.whole_file.clone(), span.clone());
        self.submit(Some(Lane::WholeFile), move |shared| {
            locked(&whole_file).absorb(
                span.bytes(),
                &|| shared.keeps_going(),
                &mut |pieces, state| {
                    shared.update(|progress| progress.ledger.accept_state(pieces, state))
                },
            );
        })
    }

    fn feed_v1_pieces(&self, span: &Arc<SpanInFlight<S>>) -> Result<(), HashingError> {
        let (v1_pieces, span) = (self.v1_pieces.clone(), span.clone());
        self.submit(Some(Lane::V1Pieces), move |shared| {
            locked(&v1_pieces).absorb(span.bytes(), &|| shared.keeps_going(), &mut |hash| {
                shared.update(|progress| progress.ledger.accept_v1_piece(hash))
            });
        })
    }

    fn feed_leaves(&mut self, span: &Arc<SpanInFlight<S>>) -> Result<(), HashingError> {
        let mut rest = span.bytes();
        if !self.unfinished_leaf.is_empty() {
            let missing = LEAF_BYTES - self.unfinished_leaf.len();
            let (head, remaining) = rest.split_at(missing.min(rest.len()));
            self.keep_for_the_unfinished_leaf(head);
            rest = remaining;
            if self.unfinished_leaf.len() == LEAF_BYTES {
                self.hash_the_carried_leaf()?;
            }
        }
        let mut start = span.bytes().len() - rest.len();
        let mut whole_leaves = rest.len() / LEAF_BYTES;
        while whole_leaves > 0 {
            let count = whole_leaves.min(LEAVES_PER_TASK);
            self.hash_leaves(span.clone(), start, count)?;
            start += count * LEAF_BYTES;
            whole_leaves -= count;
        }
        let (_, tail) = span.bytes().split_at(start);
        self.keep_for_the_unfinished_leaf(tail);
        Ok(())
    }

    fn keep_for_the_unfinished_leaf(&mut self, bytes: ForeignBytes<'_>) {
        let kept = self.unfinished_leaf.len();
        self.unfinished_leaf.resize(kept + bytes.len(), 0);
        bytes.copy_to(&mut self.unfinished_leaf[kept..]);
    }

    fn hash_the_carried_leaf(&mut self) -> Result<(), HashingError> {
        let leaf = std::mem::replace(&mut self.unfinished_leaf, Vec::with_capacity(LEAF_BYTES));
        let (first_leaf, sha256) = (self.next_leaf, self.ports.sha256);
        self.next_leaf += 1;
        self.submit(None, move |shared| {
            let hashes = vec![sha256.digest(&leaf)];
            shared.update(|progress| progress.ledger.accept_leaves(first_leaf, hashes));
        })
    }

    fn hash_leaves(
        &mut self,
        span: Arc<SpanInFlight<S>>,
        start: usize,
        count: usize,
    ) -> Result<(), HashingError> {
        let (first_leaf, sha256) = (self.next_leaf, self.ports.sha256);
        self.next_leaf += count as u64;
        self.submit(None, move |shared| {
            let (_, from_start) = span.bytes().split_at(start);
            let (mut rest, _) = from_start.split_at(count * LEAF_BYTES);
            let mut hashes = Vec::with_capacity(count);
            while !rest.is_empty() {
                if !shared.keeps_going() {
                    return;
                }
                let (leaf, remaining) = rest.split_at(LEAF_BYTES);
                hashes.push(sha256.digest_foreign(leaf));
                rest = remaining;
            }
            drop(span);
            shared.update(|progress| progress.ledger.accept_leaves(first_leaf, hashes));
        })
    }

    pub fn wait_for_room(&self, window: usize, patience: Duration) -> Result<bool, HashingError> {
        let room = self.shared.wait_until(patience, |progress| {
            progress.failure.is_some() || progress.spans_in_flight < window
        });
        self.failure()?;
        Ok(room)
    }

    pub fn take_committed(&mut self) -> Result<Committed, HashingError> {
        self.check_open()?;
        Ok(self.shared.progress().ledger.take_committed())
    }

    pub fn seal(&mut self) -> Result<(), HashingError> {
        self.check_open()?;
        self.sealed = true;
        if !self.unfinished_leaf.is_empty() {
            let hashes = vec![self.ports.sha256.digest(&self.unfinished_leaf)];
            let first_leaf = self.next_leaf;
            self.shared
                .update(|progress| progress.ledger.accept_leaves(first_leaf, hashes));
        }
        let whole_file = self.whole_file.clone();
        self.submit(Some(Lane::WholeFile), move |shared| {
            let digest = locked(&whole_file).digest();
            shared.update(|progress| progress.ledger.accept_digest(digest));
        })?;
        let (v1_pieces, pad) = (self.v1_pieces.clone(), self.layout.pad_last_v1_piece);
        self.submit(Some(Lane::V1Pieces), move |shared| {
            let last = locked(&v1_pieces).finish(pad, &|| shared.keeps_going());
            if shared.keeps_going() {
                shared.update(|progress| {
                    if let Some(hash) = last {
                        progress.ledger.accept_v1_piece(hash);
                    }
                    progress.ledger.seal_v1();
                });
            }
        })
    }

    pub fn wait_until_idle(&self, patience: Duration) -> bool {
        self.shared.wait_until(patience, |progress| {
            progress.tasks_outstanding == 0 && progress.spans_in_flight == 0
        })
    }

    pub fn collect(&mut self) -> Result<Finished, HashingError> {
        self.failure()?;
        let size = self.size;
        let finished = self.shared.progress().ledger.finish(size);
        finished.map_err(|_| self.shared.fail(HashingError::Incomplete))
    }

    pub fn finish(&mut self, patience: Duration) -> Result<Finished, HashingError> {
        self.seal()?;
        self.wait_until_idle(patience);
        self.collect()
    }

    pub fn abort(&self) {
        self.shared.fail(HashingError::Closed);
    }
}

impl<S: SpanBytes> Drop for FileHasher<S> {
    fn drop(&mut self) {
        self.shared.stopped.store(true, Ordering::Relaxed);
    }
}
