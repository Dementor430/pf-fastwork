mod support;

use std::sync::atomic::{AtomicU64, Ordering};

use pf_fastwork_core::{
    ForeignBytes, HashBackend, ResumableSha256, STATE_BYTES, Sha256Compression, Sha256Words,
    StateError, available_backends,
};
use support::{hex, known_answers, patterned_message, unhex};

const STOCK_FIXTURE: &str = include_str!("fixtures/stock_state.txt");
const STOCK_BEYOND_FOUR_GIB: &str = include_str!("fixtures/stock_beyond_four_gib.txt");
const STOCK_FIXTURE_BYTES: usize = 300_000;
const STOCK_FIXTURE_OFFSET: usize = 262_144;
const STATE_OFFSETS: [usize; 6] = [0, 64, 16_384, 262_144, 1_048_576, 1_048_640];
const MESSAGE_BYTES: usize = 1_300_007;
const BEYOND_FOUR_GIB: u64 = 5 << 30;
const INITIAL_STATE: &str =
    "00000000000000006a09e667bb67ae853c6ef372a54ff53a510e527f9b05688c1f83d9ab5be0cd19";

fn for_every_backend(check: impl Fn(&'static HashBackend)) {
    for backend in available_backends() {
        check(backend);
    }
}

fn fresh(backend: &'static HashBackend) -> ResumableSha256 {
    ResumableSha256::new(backend.sha256_compression)
}

fn digest_of(backend: &'static HashBackend, message: &[u8]) -> String {
    let mut hasher = fresh(backend);
    hasher.update(message);
    hex(&hasher.digest())
}

fn digest_in_uneven_updates(backend: &'static HashBackend, message: &[u8]) -> String {
    let mut hasher = fresh(backend);
    let mut rest = message;
    let mut step = 1;
    while !rest.is_empty() {
        let take = step.min(rest.len());
        hasher.update(&rest[..take]);
        rest = &rest[take..];
        step = step * 3 + 1;
    }
    hex(&hasher.digest())
}

fn state_at(backend: &'static HashBackend, message: &[u8], offset: usize) -> [u8; STATE_BYTES] {
    let mut hasher = fresh(backend);
    hasher.update(&message[..offset]);
    hasher.state().unwrap()
}

fn stock_fixture() -> (Vec<u8>, &'static str) {
    let mut lines = STOCK_FIXTURE.split_whitespace();
    (unhex(lines.next().unwrap()), lines.next().unwrap())
}

#[test]
fn digests_match_known_answers() {
    for_every_backend(|backend| {
        for answer in known_answers() {
            assert_eq!(
                digest_of(backend, &answer.message),
                answer.sha256,
                "{}",
                backend.name
            );
        }
    });
}

#[test]
fn uneven_updates_match_known_answers() {
    for_every_backend(|backend| {
        for answer in known_answers() {
            assert_eq!(
                digest_in_uneven_updates(backend, &answer.message),
                answer.sha256,
                "{}",
                backend.name
            );
        }
    });
}

#[test]
fn every_length_around_block_boundaries_agrees_across_backends_and_update_shapes() {
    let message = patterned_message(260);
    for length in 0..=message.len() {
        let digests: Vec<String> = available_backends()
            .iter()
            .flat_map(|backend| {
                [
                    digest_of(backend, &message[..length]),
                    digest_in_uneven_updates(backend, &message[..length]),
                ]
            })
            .collect();
        assert!(
            digests.iter().all(|digest| digest == &digests[0]),
            "length {length}"
        );
        assert_ne!(digests[0], hex(&[0; 32]));
    }
}

#[test]
fn fresh_state_is_the_initial_words_with_zero_bits() {
    for_every_backend(|backend| {
        assert_eq!(
            hex(&fresh(backend).state().unwrap()),
            INITIAL_STATE,
            "{}",
            backend.name
        );
    });
}

#[test]
fn state_and_digest_equal_what_stock_produced() {
    let (stock_state, stock_digest) = stock_fixture();
    let message = patterned_message(STOCK_FIXTURE_BYTES);
    for_every_backend(|backend| {
        let mut hasher = fresh(backend);
        hasher.update(&message[..STOCK_FIXTURE_OFFSET]);
        assert_eq!(
            hasher.state().unwrap().as_slice(),
            stock_state,
            "{}",
            backend.name
        );
        hasher.update(&message[STOCK_FIXTURE_OFFSET..]);
        assert_eq!(hex(&hasher.digest()), stock_digest, "{}", backend.name);
    });
}

#[test]
fn resumes_from_stock_state() {
    let (stock_state, stock_digest) = stock_fixture();
    let message = patterned_message(STOCK_FIXTURE_BYTES);
    for_every_backend(|backend| {
        let mut hasher = ResumableSha256::restore(
            backend.sha256_compression,
            &stock_state,
            STOCK_FIXTURE_OFFSET as u64,
        )
        .unwrap();
        assert_eq!(hasher.byte_count(), STOCK_FIXTURE_OFFSET as u64);
        hasher.update(&message[STOCK_FIXTURE_OFFSET..]);
        assert_eq!(hex(&hasher.digest()), stock_digest, "{}", backend.name);
    });
}

#[test]
fn state_moves_between_backends_at_every_offset() {
    let message = patterned_message(MESSAGE_BYTES);
    let expected = digest_of(&available_backends()[0], &message);
    for writer in available_backends() {
        for reader in available_backends() {
            for offset in STATE_OFFSETS {
                let state = state_at(writer, &message, offset);
                let mut resumed =
                    ResumableSha256::restore(reader.sha256_compression, &state, offset as u64)
                        .unwrap();
                assert_eq!(resumed.state().unwrap(), state);
                resumed.update(&message[offset..]);
                assert_eq!(
                    hex(&resumed.digest()),
                    expected,
                    "{} to {} at {offset}",
                    writer.name,
                    reader.name
                );
            }
        }
    }
}

#[test]
fn digest_does_not_end_the_stream() {
    let message = patterned_message(MESSAGE_BYTES);
    for_every_backend(|backend| {
        let mut hasher = fresh(backend);
        hasher.update(&message[..1000]);
        assert_eq!(hex(&hasher.digest()), digest_of(backend, &message[..1000]));
        assert_eq!(hasher.digest(), hasher.digest());
        hasher.update(&message[1000..]);
        assert_eq!(hex(&hasher.digest()), digest_of(backend, &message));
    });
}

#[test]
fn clone_continues_independently() {
    let message = patterned_message(1000);
    for_every_backend(|backend| {
        let mut original = fresh(backend);
        original.update(&message[..500]);
        let mut copy = original.clone();
        copy.update(&message[500..]);
        assert_eq!(hex(&original.digest()), digest_of(backend, &message[..500]));
        assert_eq!(hex(&copy.digest()), digest_of(backend, &message));
    });
}

#[test]
fn foreign_update_equals_slice_update() {
    let message = patterned_message(MESSAGE_BYTES);
    for_every_backend(|backend| {
        let (head, tail) = ForeignBytes::from_slice(&message).split_at(100);
        let mut hasher = fresh(backend);
        hasher.update_foreign(head);
        hasher.update_foreign(unsafe { ForeignBytes::readable_for(std::ptr::null(), 0) });
        hasher.update_foreign(tail);
        assert_eq!(hasher.byte_count(), message.len() as u64);
        assert_eq!(
            hex(&hasher.digest()),
            digest_of(backend, &message),
            "{}",
            backend.name
        );
    });
}

struct CountedBlocks;

static COUNTED_BYTES: AtomicU64 = AtomicU64::new(0);

impl Sha256Compression for CountedBlocks {
    fn compress(&self, _words: &mut Sha256Words, whole_blocks: ForeignBytes<'_>) {
        COUNTED_BYTES.fetch_add(whole_blocks.len() as u64, Ordering::Relaxed);
    }
}

#[cfg(target_pointer_width = "64")]
#[test]
fn one_update_longer_than_four_gib_counts_every_byte() {
    let unread =
        unsafe { ForeignBytes::readable_for(std::ptr::dangling(), BEYOND_FOUR_GIB as usize) };
    let mut hasher = ResumableSha256::new(&CountedBlocks);
    hasher.update_foreign(unread);
    assert_eq!(COUNTED_BYTES.load(Ordering::Relaxed), BEYOND_FOUR_GIB);
    assert_eq!(hasher.byte_count(), BEYOND_FOUR_GIB);
    assert_eq!(
        hasher.state().unwrap()[..8],
        (BEYOND_FOUR_GIB * 8).to_be_bytes()
    );
}

#[test]
fn digest_and_state_beyond_four_gib_equal_what_stock_produced() {
    let mut lines = STOCK_BEYOND_FOUR_GIB.split_whitespace();
    let state = unhex(lines.next().unwrap());
    let state_after_two_blocks = unhex(lines.next().unwrap());
    let digest = lines.next().unwrap();
    let tail = patterned_message(1000);
    for_every_backend(|backend| {
        let mut hasher =
            ResumableSha256::restore(backend.sha256_compression, &state, BEYOND_FOUR_GIB).unwrap();
        hasher.update(&tail[..128]);
        assert_eq!(
            hasher.state().unwrap().as_slice(),
            state_after_two_blocks,
            "{}",
            backend.name
        );
        hasher.update(&tail[128..]);
        assert_eq!(hex(&hasher.digest()), digest, "{}", backend.name);
    });
}

#[test]
fn restore_refuses_an_offset_whose_bit_count_overflows() {
    for_every_backend(|backend| {
        let zero_bits = fresh(backend).state().unwrap();
        for overflowing in [1 << 61, 1 << 62, 1 << 63] {
            assert_eq!(
                ResumableSha256::restore(backend.sha256_compression, &zero_bits, overflowing).err(),
                Some(StateError::OffsetMismatch),
                "offset {overflowing}"
            );
        }
    });
}

#[test]
fn state_is_refused_off_a_block_boundary() {
    let message = patterned_message(200);
    for_every_backend(|backend| {
        for length in [1, 63, 65, 100, 127, 129] {
            let mut hasher = fresh(backend);
            hasher.update(&message[..length]);
            assert_eq!(
                hasher.state(),
                Err(StateError::NotAtBlockBoundary),
                "length {length}"
            );
        }
    });
}

#[test]
fn restore_refuses_a_state_of_the_wrong_size() {
    for_every_backend(|backend| {
        let state = fresh(backend).state().unwrap();
        for wrong in [
            &state[..0],
            &state[..39],
            [state.as_slice(), &[0]].concat().as_slice(),
        ] {
            assert_eq!(
                ResumableSha256::restore(backend.sha256_compression, wrong, 0).err(),
                Some(StateError::InvalidState)
            );
        }
    });
}

#[test]
fn restore_refuses_an_unaligned_offset() {
    let message = patterned_message(STOCK_FIXTURE_OFFSET);
    for_every_backend(|backend| {
        let state = state_at(backend, &message, STOCK_FIXTURE_OFFSET);
        for unaligned in [1, 63, STOCK_FIXTURE_OFFSET as u64 + 1, u64::MAX] {
            assert_eq!(
                ResumableSha256::restore(backend.sha256_compression, &state, unaligned).err(),
                Some(StateError::InvalidState)
            );
        }
    });
}

#[test]
fn restore_refuses_a_state_taken_at_another_offset() {
    let message = patterned_message(STOCK_FIXTURE_OFFSET);
    for_every_backend(|backend| {
        let state = state_at(backend, &message, STOCK_FIXTURE_OFFSET);
        for elsewhere in [0, 64, 262_080, 262_208, 524_288, 1 << 61, u64::MAX - 63] {
            assert_eq!(
                ResumableSha256::restore(backend.sha256_compression, &state, elsewhere).err(),
                Some(StateError::OffsetMismatch),
                "offset {elsewhere}"
            );
        }
    });
}

#[test]
fn bit_count_beyond_four_gib_survives_restore_and_export() {
    for_every_backend(|backend| {
        let mut state = fresh(backend).state().unwrap();
        state[..8].copy_from_slice(&(BEYOND_FOUR_GIB * 8).to_be_bytes());
        let mut hasher =
            ResumableSha256::restore(backend.sha256_compression, &state, BEYOND_FOUR_GIB).unwrap();
        assert_eq!(hasher.state().unwrap(), state);
        hasher.update(&[0; 64]);
        let advanced = hasher.state().unwrap();
        assert_eq!(advanced[..8], ((BEYOND_FOUR_GIB + 64) * 8).to_be_bytes());
    });
}

#[test]
fn errors_use_the_wording_of_stock() {
    assert_eq!(
        StateError::NotAtBlockBoundary.to_string(),
        "SHA-256 checkpoint requires a 64-byte boundary"
    );
    assert_eq!(
        StateError::InvalidState.to_string(),
        "invalid SHA-256 checkpoint"
    );
    assert_eq!(
        StateError::OffsetMismatch.to_string(),
        "SHA-256 checkpoint length does not match source offset"
    );
}
