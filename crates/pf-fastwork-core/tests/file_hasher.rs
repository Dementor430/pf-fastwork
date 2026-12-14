mod support;

use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

use pf_fastwork_core::adapters::thread_pool::ThreadPool;
use pf_fastwork_core::{
    Executor, FileHasher, Finished, ForeignBytes, HashPorts, HashingError, Lane, Layout, Resume,
    STATE_BYTES, Sha256Digest, Sha256OneShot, SpanBytes, available_backends,
};
use support::pipeline::{
    Expected, Inline, LEAF, OwnedSpan, Randomness, Reordering, SMALLEST_PIECE, ports_of,
    sequential_reference, spans_cut_at, spans_of,
};
use support::{hex, patterned_message};

const STOCK: &str = include_str!("fixtures/stock_file_hashes.txt");
const PIECE: usize = SMALLEST_PIECE as usize;
const PATIENCE: Duration = Duration::from_secs(60);

fn layout(piece_length: u64, pad_last_v1_piece: bool) -> Layout {
    Layout {
        piece_length,
        pad_last_v1_piece,
        keep_leaves: true,
    }
}

fn default_ports() -> HashPorts {
    ports_of(available_backends()[0].name)
}

fn as_expected(finished: Finished) -> Expected {
    Expected {
        size: finished.size,
        v1: finished.v1,
        roots: finished.roots,
        tail_leaves: finished.tail_leaves,
        leaves: finished.leaves,
        sha256: finished.sha256,
    }
}

fn hashed_inline(spans: Vec<OwnedSpan>, ports: HashPorts, layout: Layout) -> Expected {
    let mut hasher = FileHasher::new(Arc::new(Inline), ports, layout).unwrap();
    for span in spans {
        hasher.add(span).unwrap();
    }
    as_expected(hasher.finish(PATIENCE).unwrap())
}

fn or_dash(text: String) -> String {
    if text.is_empty() { "-".into() } else { text }
}

#[test]
fn hashes_equal_the_hashes_stock_computes() {
    let mut checked = 0;
    for line in STOCK.lines().filter(|line| line.starts_with("file ")) {
        let fields: Vec<&str> = line.split(' ').collect();
        let size: usize = fields[1].parse().unwrap();
        let piece_length: u64 = fields[2].parse().unwrap();
        let padded = fields[3] == "1";
        let data = patterned_message(size);
        for backend in available_backends() {
            for span in [1 << 30, PIECE + 1, 3 * LEAF + 7] {
                let actual = hashed_inline(
                    spans_of(&data, span),
                    ports_of(backend.name),
                    layout(piece_length, padded),
                );
                let leaves = backend.sha256.digest(&actual.leaves);
                let rendered = [
                    or_dash(hex(&actual.v1)),
                    or_dash(hex(&actual.roots)),
                    or_dash(hex(&actual.tail_leaves)),
                    hex(&leaves),
                    hex(&actual.sha256),
                ];
                assert_eq!(actual.size, size as u64);
                assert_eq!(rendered.as_slice(), &fields[4..], "{line} span {span}");
            }
        }
        checked += 1;
    }
    assert_eq!(checked, 16);
}

#[test]
fn the_sequential_reference_agrees_with_stock() {
    for line in STOCK.lines().filter(|line| line.starts_with("file ")) {
        let fields: Vec<&str> = line.split(' ').collect();
        let data = patterned_message(fields[1].parse().unwrap());
        let reference = sequential_reference(&data, fields[2].parse().unwrap(), fields[3] == "1");
        assert_eq!(or_dash(hex(&reference.v1)), fields[4]);
        assert_eq!(or_dash(hex(&reference.roots)), fields[5]);
        assert_eq!(or_dash(hex(&reference.tail_leaves)), fields[6]);
        assert_eq!(hex(&reference.sha256), fields[8]);
    }
}

const ADVERSARIAL_SPANS: [usize; 22] = [
    1,
    63,
    64,
    65,
    LEAF - 1,
    LEAF,
    LEAF + 1,
    2 * LEAF,
    3 * LEAF + 7,
    PIECE / 2,
    PIECE - LEAF,
    PIECE - 1,
    PIECE,
    PIECE + 1,
    PIECE + LEAF,
    PIECE + PIECE / 2,
    2 * PIECE - 1,
    2 * PIECE,
    2 * PIECE + 1,
    3 * PIECE + LEAF + 5,
    5 * PIECE,
    64 * PIECE,
];
const ADVERSARIAL_SIZES: [usize; 14] = [
    0,
    1,
    LEAF - 1,
    LEAF,
    LEAF + 1,
    PIECE - LEAF + 1,
    PIECE - 1,
    PIECE,
    PIECE + 1,
    2 * PIECE,
    2 * PIECE + LEAF,
    3 * PIECE + 2 * LEAF + 7,
    4 * PIECE - 1,
    5 * PIECE + 123,
];

#[test]
fn every_fixed_span_size_gives_the_sequential_reference() {
    let message = patterned_message(5 * PIECE + 123);
    for size in ADVERSARIAL_SIZES {
        let data = &message[..size];
        for padded in [false, true] {
            let reference = sequential_reference(data, SMALLEST_PIECE, padded);
            for span in ADVERSARIAL_SPANS {
                if span < 64 && size > PIECE + 1 {
                    continue;
                }
                let actual = hashed_inline(
                    spans_of(data, span),
                    default_ports(),
                    layout(SMALLEST_PIECE, padded),
                );
                assert!(
                    actual == reference,
                    "size {size} span {span} padded {padded}"
                );
            }
        }
    }
}

#[test]
fn random_span_sizes_and_piece_lengths_give_the_sequential_reference_on_every_backend() {
    let message = patterned_message(9 * PIECE + 4321);
    let mut randomness = Randomness(0x5eed_1234_abcd_ef01);
    for round in 0..120 {
        let piece_length = [2 * LEAF, 4 * LEAF, PIECE, 2 * PIECE, 4 * PIECE][round % 5];
        let size = match round % 4 {
            0 => randomness.below(message.len() as u64 + 1) as usize,
            1 => piece_length * (1 + randomness.below(3) as usize),
            2 => piece_length * (1 + randomness.below(3) as usize) + 1,
            _ => LEAF * randomness.below(40) as usize + randomness.below(3) as usize,
        }
        .min(message.len());
        let data = &message[..size];
        let padded = round % 2 == 0;
        let mut lengths = Vec::new();
        let mut planned = 0;
        while planned < size {
            let length = match randomness.below(6) {
                0 => 1 + randomness.below(100) as usize,
                1 => LEAF,
                2 => piece_length,
                3 => piece_length + 1 + randomness.below(LEAF as u64) as usize,
                4 => 1 + randomness.below(3 * piece_length as u64) as usize,
                _ => LEAF * (1 + randomness.below(20) as usize) - randomness.below(2) as usize,
            };
            lengths.push(length);
            planned += length;
        }
        let reference = sequential_reference(data, piece_length as u64, padded);
        for backend in available_backends() {
            let actual = hashed_inline(
                spans_cut_at(data, lengths.clone()),
                ports_of(backend.name),
                layout(piece_length as u64, padded),
            );
            assert!(
                actual == reference,
                "round {round} size {size} piece {piece_length} padded {padded} {lengths:?} {}",
                backend.name
            );
        }
    }
}

#[test]
fn empty_spans_change_nothing() {
    let data = patterned_message(PIECE + LEAF + 3);
    let mut spans = vec![OwnedSpan(Vec::new())];
    for span in spans_of(&data, LEAF + 1) {
        spans.push(span);
        spans.push(OwnedSpan(Vec::new()));
    }
    assert_eq!(
        hashed_inline(spans, default_ports(), layout(SMALLEST_PIECE, true)),
        sequential_reference(&data, SMALLEST_PIECE, true)
    );
}

#[test]
fn results_are_committed_in_order_whatever_order_the_executor_runs_tasks_in() {
    let data = patterned_message(6 * PIECE + 3 * LEAF + 11);
    let reference = sequential_reference(&data, SMALLEST_PIECE, true);
    for seed in 1..40u64 {
        let executor = Arc::new(Reordering::seeded(seed));
        let mut hasher = FileHasher::new(
            executor.clone(),
            default_ports(),
            layout(SMALLEST_PIECE, true),
        )
        .unwrap();
        let mut randomness = Randomness(seed);
        for span in spans_of(&data, PIECE + LEAF + 1 + seed as usize) {
            hasher.add(span).unwrap();
            executor.run_some(randomness.below(4) as usize);
        }
        hasher.seal().unwrap();
        executor.run_all();
        assert!(hasher.wait_until_idle(Duration::ZERO));
        assert!(
            as_expected(hasher.collect().unwrap()) == reference,
            "seed {seed}"
        );
    }
}

#[test]
fn leaves_hashed_latest_first_are_still_committed_first_to_last() {
    let data = patterned_message(4 * PIECE);
    let executor = Arc::new(Reordering::seeded(3));
    let mut hasher = FileHasher::new(
        executor.clone(),
        default_ports(),
        layout(SMALLEST_PIECE, false),
    )
    .unwrap();
    for span in spans_of(&data, PIECE) {
        hasher.add(span).unwrap();
    }
    hasher.seal().unwrap();
    executor.run_any_order_tasks_latest_first();
    executor.run_all();
    assert_eq!(
        as_expected(hasher.collect().unwrap()),
        sequential_reference(&data, SMALLEST_PIECE, false)
    );
}

#[test]
fn nothing_is_committed_before_every_hash_of_a_piece_has_arrived() {
    let data = patterned_message(3 * PIECE);
    let executor = Arc::new(Reordering::seeded(9));
    let mut hasher = FileHasher::new(
        executor.clone(),
        default_ports(),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    for span in spans_of(&data, PIECE) {
        hasher.add(span).unwrap();
    }
    let reference = sequential_reference(&data, SMALLEST_PIECE, true);
    let mut offset = 0;
    let mut v1 = Vec::new();
    let mut roots = Vec::new();
    let mut leaves = Vec::new();
    while executor.held_tasks() > 0 {
        executor.run_some(1);
        let committed = hasher.take_committed().unwrap();
        assert!(committed.offset >= offset);
        assert_eq!(committed.offset % SMALLEST_PIECE, 0);
        offset = committed.offset;
        v1.extend(committed.v1);
        roots.extend(committed.roots);
        leaves.extend(committed.leaves);
        let pieces = (offset / SMALLEST_PIECE) as usize;
        assert_eq!(v1, reference.v1[..pieces * 20]);
        assert_eq!(roots, reference.roots[..pieces * 32]);
        assert_eq!(leaves, reference.leaves[..pieces * 16 * 32]);
    }
    assert_eq!(offset, 3 * SMALLEST_PIECE);
}

#[test]
fn a_piece_is_committed_only_when_all_three_kinds_of_hash_have_reached_it() {
    let data = patterned_message(3 * PIECE);
    let held_back = [
        (Some(Lane::V1Pieces), None, Some(Lane::WholeFile)),
        (Some(Lane::WholeFile), None, Some(Lane::V1Pieces)),
        (Some(Lane::WholeFile), Some(Lane::V1Pieces), None),
    ];
    for (first, second, last) in held_back {
        let executor = Arc::new(Reordering::seeded(11));
        let mut hasher = FileHasher::new(
            executor.clone(),
            default_ports(),
            layout(SMALLEST_PIECE, true),
        )
        .unwrap();
        hasher.add(OwnedSpan(data.clone())).unwrap();
        for lane in [first, second].into_iter().flatten() {
            executor.run_lane(lane);
        }
        if last.is_some() {
            executor.run_any_order_tasks_latest_first();
        }
        assert_eq!(
            hasher.take_committed().unwrap().offset,
            0,
            "{last:?} held back"
        );
        executor.run_all();
        let committed = hasher.take_committed().unwrap();
        let mut whole = pf_fastwork_core::ResumableSha256::new(default_ports().sha256_compression);
        whole.update(&data);
        assert_eq!(committed.offset, 3 * SMALLEST_PIECE);
        assert_eq!(committed.sha256_state, whole.state().unwrap());
    }
}

#[test]
fn committed_state_resumes_stock_compatible_hashing_at_every_piece_boundary() {
    let data = patterned_message(4 * PIECE + LEAF + 9);
    let reference = sequential_reference(&data, SMALLEST_PIECE, true);
    for stop_after_spans in 1..=4 {
        let mut first = FileHasher::new(
            Arc::new(Inline),
            default_ports(),
            layout(SMALLEST_PIECE, true),
        )
        .unwrap();
        for span in spans_of(&data, PIECE + 100)
            .into_iter()
            .take(stop_after_spans)
        {
            first.add(span).unwrap();
        }
        let committed = first.take_committed().unwrap();
        let pieces = (stop_after_spans * (PIECE + 100)) / PIECE;
        assert_eq!(committed.offset, (pieces * PIECE) as u64);
        let offset = committed.offset as usize;
        let mut whole = pf_fastwork_core::ResumableSha256::new(default_ports().sha256_compression);
        whole.update(&data[..offset]);
        assert_eq!(committed.sha256_state, whole.state().unwrap());
        drop(first);

        let mut second = FileHasher::resume(
            Arc::new(Inline),
            default_ports(),
            layout(SMALLEST_PIECE, true),
            Resume {
                offset: committed.offset,
                sha256_state: &committed.sha256_state,
                v1: &committed.v1,
                roots: &committed.roots,
            },
        )
        .unwrap();
        for span in spans_of(&data[offset..], 3 * LEAF + 1) {
            second.add(span).unwrap();
        }
        let finished = as_expected(second.finish(PATIENCE).unwrap());
        assert_eq!(finished.size, reference.size);
        assert_eq!(finished.v1, reference.v1);
        assert_eq!(finished.roots, reference.roots);
        assert_eq!(finished.tail_leaves, reference.tail_leaves);
        assert_eq!(finished.sha256, reference.sha256);
        assert_eq!(
            [committed.leaves, finished.leaves].concat(),
            reference.leaves
        );
    }
}

#[test]
fn a_fresh_hasher_reports_offset_zero_with_the_initial_state() {
    let mut hasher = FileHasher::<OwnedSpan>::new(
        Arc::new(Inline),
        default_ports(),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    let committed = hasher.take_committed().unwrap();
    let initial = pf_fastwork_core::ResumableSha256::new(default_ports().sha256_compression);
    assert_eq!(committed.offset, 0);
    assert_eq!(committed.sha256_state, initial.state().unwrap());
    assert!(committed.v1.is_empty() && committed.roots.is_empty() && committed.leaves.is_empty());
}

#[test]
fn taking_committed_progress_twice_yields_each_hash_once() {
    let data = patterned_message(3 * PIECE + 5);
    let mut hasher = FileHasher::new(
        Arc::new(Inline),
        default_ports(),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    let reference = sequential_reference(&data, SMALLEST_PIECE, true);
    let mut spans = spans_of(&data, PIECE).into_iter();
    hasher.add(spans.next().unwrap()).unwrap();
    hasher.add(spans.next().unwrap()).unwrap();
    let first = hasher.take_committed().unwrap();
    let again = hasher.take_committed().unwrap();
    assert_eq!(first.offset, 2 * SMALLEST_PIECE);
    assert_eq!(first.v1, reference.v1[..40]);
    assert_eq!(again.offset, 2 * SMALLEST_PIECE);
    assert_eq!(again.sha256_state, first.sha256_state);
    assert!(again.v1.is_empty() && again.roots.is_empty() && again.leaves.is_empty());
    for span in spans {
        hasher.add(span).unwrap();
    }
    let second = hasher.take_committed().unwrap();
    assert_eq!(second.offset, 3 * SMALLEST_PIECE);
    assert_eq!(second.v1, reference.v1[40..60]);
    assert_eq!(second.roots, reference.roots[64..96]);
    let finished = hasher.finish(PATIENCE).unwrap();
    assert_eq!(finished.v1, reference.v1);
    assert_eq!(
        [first.leaves, second.leaves, finished.leaves].concat(),
        reference.leaves
    );
}

#[test]
fn leaves_are_not_kept_when_the_layout_says_so() {
    let data = patterned_message(2 * PIECE + LEAF + 5);
    let mut hasher = FileHasher::new(
        Arc::new(Inline),
        default_ports(),
        Layout {
            piece_length: SMALLEST_PIECE,
            pad_last_v1_piece: true,
            keep_leaves: false,
        },
    )
    .unwrap();
    for span in spans_of(&data, PIECE) {
        hasher.add(span).unwrap();
    }
    assert!(hasher.take_committed().unwrap().leaves.is_empty());
    let finished = hasher.finish(PATIENCE).unwrap();
    let reference = sequential_reference(&data, SMALLEST_PIECE, true);
    assert!(finished.leaves.is_empty());
    assert_eq!(finished.tail_leaves, reference.tail_leaves);
    assert_eq!(finished.roots, reference.roots);
}

#[test]
fn resume_refuses_what_does_not_describe_a_piece_boundary() {
    let state = pf_fastwork_core::ResumableSha256::new(default_ports().sha256_compression)
        .state()
        .unwrap();
    let mut at_one_piece =
        pf_fastwork_core::ResumableSha256::new(default_ports().sha256_compression);
    at_one_piece.update(&patterned_message(PIECE));
    let at_one_piece = at_one_piece.state().unwrap();
    let attempt = |offset: u64, sha256_state: &[u8], v1: &[u8], roots: &[u8]| {
        FileHasher::<OwnedSpan>::resume(
            Arc::new(Inline),
            default_ports(),
            layout(SMALLEST_PIECE, true),
            Resume {
                offset,
                sha256_state,
                v1,
                roots,
            },
        )
        .err()
    };
    assert_eq!(
        attempt(SMALLEST_PIECE, &at_one_piece, &[0; 20], &[0; 32]),
        None
    );
    assert_eq!(
        attempt(SMALLEST_PIECE + 64, &at_one_piece, &[0; 20], &[0; 32]),
        Some(HashingError::ResumeOffset)
    );
    assert_eq!(
        attempt(SMALLEST_PIECE, &at_one_piece, &[0; 19], &[0; 32]),
        Some(HashingError::ResumeHashes)
    );
    assert_eq!(
        attempt(SMALLEST_PIECE, &at_one_piece, &[0; 20], &[0; 64]),
        Some(HashingError::ResumeHashes)
    );
    assert_eq!(
        attempt(SMALLEST_PIECE, &state, &[0; 20], &[0; 32]),
        Some(HashingError::ResumeState(
            pf_fastwork_core::StateError::OffsetMismatch
        ))
    );
    assert_eq!(
        attempt(
            SMALLEST_PIECE,
            &at_one_piece[..STATE_BYTES - 1],
            &[0; 20],
            &[0; 32]
        ),
        Some(HashingError::ResumeState(
            pf_fastwork_core::StateError::InvalidState
        ))
    );
}

#[test]
fn piece_lengths_that_are_not_whole_leaves_are_refused() {
    for piece_length in [0, 1, 16_383, 16_385, 262_145] {
        let refused = FileHasher::<OwnedSpan>::new(
            Arc::new(Inline),
            default_ports(),
            layout(piece_length, true),
        );
        assert_eq!(refused.err(), Some(HashingError::PieceLength));
    }
}

#[test]
fn a_finished_hasher_refuses_more_work() {
    let mut hasher = FileHasher::new(
        Arc::new(Inline),
        default_ports(),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    hasher.add(OwnedSpan(vec![1, 2, 3])).unwrap();
    hasher.finish(PATIENCE).unwrap();
    assert_eq!(
        hasher.add(OwnedSpan(vec![4])).err(),
        Some(HashingError::Finished)
    );
    assert_eq!(hasher.finish(PATIENCE).err(), Some(HashingError::Finished));
}

struct CountedSpan {
    bytes: Vec<u8>,
    alive: Arc<AtomicUsize>,
}

impl CountedSpan {
    fn new(bytes: Vec<u8>, alive: &Arc<AtomicUsize>) -> Self {
        alive.fetch_add(1, Ordering::SeqCst);
        Self {
            bytes,
            alive: alive.clone(),
        }
    }
}

impl SpanBytes for CountedSpan {
    fn bytes(&self) -> ForeignBytes<'_> {
        ForeignBytes::from_slice(&self.bytes)
    }
}

impl Drop for CountedSpan {
    fn drop(&mut self) {
        self.alive.fetch_sub(1, Ordering::SeqCst);
    }
}

#[test]
fn spans_are_held_until_every_task_is_done_with_them_and_dropped_right_after() {
    let alive = Arc::new(AtomicUsize::new(0));
    let executor = Arc::new(Reordering::seeded(5));
    let mut hasher = FileHasher::new(
        executor.clone(),
        default_ports(),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    let data = patterned_message(2 * PIECE);
    hasher
        .add(CountedSpan::new(data[..PIECE].to_vec(), &alive))
        .unwrap();
    hasher
        .add(CountedSpan::new(data[PIECE..].to_vec(), &alive))
        .unwrap();
    assert_eq!(hasher.spans_in_flight(), 2);
    assert_eq!(hasher.wait_for_room(2, Duration::ZERO), Ok(false));
    assert_eq!(hasher.wait_for_room(3, Duration::ZERO), Ok(true));
    while executor.held_tasks() > 1 {
        assert!(alive.load(Ordering::SeqCst) >= 1);
        executor.run_some(1);
    }
    assert_eq!(alive.load(Ordering::SeqCst), 1);
    assert_eq!(hasher.spans_in_flight(), 1);
    executor.run_all();
    assert_eq!(alive.load(Ordering::SeqCst), 0);
    assert_eq!(hasher.spans_in_flight(), 0);
    assert_eq!(hasher.wait_for_room(1, Duration::ZERO), Ok(true));
}

#[test]
fn abort_makes_waiting_tasks_drop_their_spans_without_hashing_and_refuses_more_work() {
    let alive = Arc::new(AtomicUsize::new(0));
    let executor = Arc::new(Reordering::seeded(5));
    let mut hasher = FileHasher::new(
        executor.clone(),
        counting_ports(&COUNTING_AFTER_ABORT),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    for _ in 0..3 {
        hasher
            .add(CountedSpan::new(patterned_message(PIECE), &alive))
            .unwrap();
    }
    hasher.abort();
    executor.run_all();
    assert_eq!(LEAVES_HASHED_AFTER_ABORT.load(Ordering::SeqCst), 0);
    assert_eq!(alive.load(Ordering::SeqCst), 0);
    assert!(hasher.wait_until_idle(Duration::ZERO));
    let refused = hasher.add(CountedSpan::new(vec![1], &alive)).err();
    assert_eq!(refused, Some(HashingError::Closed));
    assert_eq!(alive.load(Ordering::SeqCst), 0);
    assert_eq!(hasher.finish(PATIENCE).err(), Some(HashingError::Closed));
    assert_eq!(hasher.take_committed().err(), Some(HashingError::Closed));
    assert_eq!(
        hasher.wait_for_room(1, Duration::ZERO),
        Err(HashingError::Closed)
    );
}

#[test]
fn dropping_the_hasher_stops_the_tasks_it_left_behind() {
    let alive = Arc::new(AtomicUsize::new(0));
    let executor = Arc::new(Reordering::seeded(5));
    let mut hasher = FileHasher::new(
        executor.clone(),
        counting_ports(&COUNTING_AFTER_DROP),
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    hasher
        .add(CountedSpan::new(patterned_message(PIECE), &alive))
        .unwrap();
    drop(hasher);
    executor.run_all();
    assert_eq!(LEAVES_HASHED_AFTER_DROP.load(Ordering::SeqCst), 0);
    assert_eq!(alive.load(Ordering::SeqCst), 0);
}

static LEAVES_HASHED_AFTER_ABORT: AtomicUsize = AtomicUsize::new(0);
static LEAVES_HASHED_AFTER_DROP: AtomicUsize = AtomicUsize::new(0);

struct CountingSha256(&'static AtomicUsize);

impl Sha256OneShot for CountingSha256 {
    fn digest_foreign(&self, data: ForeignBytes<'_>) -> Sha256Digest {
        self.0.fetch_add(1, Ordering::SeqCst);
        available_backends()[0].sha256.digest_foreign(data)
    }
}

fn counting_ports(counter: &'static CountingSha256) -> HashPorts {
    HashPorts {
        sha256: counter,
        ..default_ports()
    }
}

static COUNTING_AFTER_ABORT: CountingSha256 = CountingSha256(&LEAVES_HASHED_AFTER_ABORT);
static COUNTING_AFTER_DROP: CountingSha256 = CountingSha256(&LEAVES_HASHED_AFTER_DROP);

struct PanickingSha256;

impl Sha256OneShot for PanickingSha256 {
    fn digest_foreign(&self, _data: ForeignBytes<'_>) -> Sha256Digest {
        panic!("deliberate failure inside a worker")
    }
}

#[test]
fn a_worker_that_panics_fails_the_hasher_instead_of_hanging_it() {
    let pool = Arc::new(ThreadPool::start(2, "pf-panic").unwrap());
    let alive = Arc::new(AtomicUsize::new(0));
    let mut hasher = FileHasher::new(
        pool.clone(),
        HashPorts {
            sha256: &PanickingSha256,
            ..default_ports()
        },
        layout(SMALLEST_PIECE, true),
    )
    .unwrap();
    hasher
        .add(CountedSpan::new(patterned_message(4 * PIECE), &alive))
        .unwrap();
    assert_eq!(
        hasher.finish(PATIENCE).err(),
        Some(HashingError::WorkerFailed)
    );
    assert!(hasher.wait_until_idle(PATIENCE));
    assert_eq!(alive.load(Ordering::SeqCst), 0);
    assert_eq!(
        hasher.add(CountedSpan::new(vec![1], &alive)).err(),
        Some(HashingError::WorkerFailed)
    );
}

#[test]
fn a_closed_executor_fails_the_hasher_and_releases_the_span() {
    let pool = Arc::new(ThreadPool::start(1, "pf-shut").unwrap());
    let alive = Arc::new(AtomicUsize::new(0));
    let mut hasher =
        FileHasher::new(pool.clone(), default_ports(), layout(SMALLEST_PIECE, true)).unwrap();
    pool.close();
    assert_eq!(
        hasher
            .add(CountedSpan::new(patterned_message(PIECE), &alive))
            .err(),
        Some(HashingError::ExecutorClosed)
    );
    assert_eq!(alive.load(Ordering::SeqCst), 0);
    assert_eq!(
        hasher.finish(PATIENCE).err(),
        Some(HashingError::ExecutorClosed)
    );
}

#[test]
fn every_worker_count_on_the_thread_pool_gives_the_sequential_reference() {
    let data = patterned_message(40 * PIECE + 5 * LEAF + 77);
    for padded in [false, true] {
        let reference = sequential_reference(&data, 2 * SMALLEST_PIECE, padded);
        for workers in [1, 2, 3, 8] {
            let pool = Arc::new(ThreadPool::start(workers, "pf-count").unwrap());
            for span in [LEAF + 1, PIECE + PIECE / 2, 7 * PIECE + 13] {
                let mut hasher = FileHasher::new(
                    pool.clone() as Arc<dyn Executor>,
                    default_ports(),
                    layout(2 * SMALLEST_PIECE, padded),
                )
                .unwrap();
                for span in spans_of(&data, span) {
                    assert_eq!(hasher.wait_for_room(3, PATIENCE), Ok(true));
                    hasher.add(span).unwrap();
                    assert!(hasher.spans_in_flight() <= 3);
                }
                let finished = as_expected(hasher.finish(PATIENCE).unwrap());
                assert!(finished == reference, "workers {workers} span {span}");
            }
        }
    }
}

#[test]
fn one_pool_serves_several_files_one_after_another_and_at_once() {
    let pool = Arc::new(ThreadPool::start(3, "pf-shared").unwrap());
    let first = patterned_message(5 * PIECE + 1);
    let second: Vec<u8> = first.iter().rev().copied().collect();
    let mut hashers = Vec::new();
    for _ in 0..2 {
        hashers.push(
            FileHasher::new(
                pool.clone() as Arc<dyn Executor>,
                default_ports(),
                layout(SMALLEST_PIECE, true),
            )
            .unwrap(),
        );
    }
    for (one, other) in spans_of(&first, PIECE - 5)
        .into_iter()
        .zip(spans_of(&second, PIECE - 5))
    {
        hashers[0].add(one).unwrap();
        hashers[1].add(other).unwrap();
    }
    assert_eq!(
        as_expected(hashers[1].finish(PATIENCE).unwrap()),
        sequential_reference(&second, SMALLEST_PIECE, true)
    );
    assert_eq!(
        as_expected(hashers[0].finish(PATIENCE).unwrap()),
        sequential_reference(&first, SMALLEST_PIECE, true)
    );
}

#[test]
fn the_last_v1_piece_is_padded_with_zeros_up_to_the_largest_stock_piece_length() {
    let largest = 256u64 << 20;
    let data = patterned_message(100);
    let actual = hashed_inline(
        vec![OwnedSpan(data.clone())],
        default_ports(),
        layout(largest, true),
    );
    let mut padded = data.clone();
    padded.resize(largest as usize, 0);
    assert_eq!(
        actual.v1,
        available_backends()[0].sha1.digest(&padded).to_vec()
    );
    assert!(actual.roots.is_empty());
    assert_eq!(actual.tail_leaves.len(), 32);
}
