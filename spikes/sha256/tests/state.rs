use sha2::{Digest, Sha256};
use sha256_spike::{
    AwsLcBlocks, AwsLcContext, CryptogamsBlocks, DotAsmBlocks, OpenSslContext, ResumableSha256,
    Sha2Compress, Sha2Serialized, StateError,
};

const STOCK_FIXTURE: &str = include_str!("fixtures/stock_checkpoint.txt");
const STOCK_FIXTURE_BYTES: usize = 300_000;
const STOCK_FIXTURE_OFFSET: usize = 262_144;
const CHECKPOINT_OFFSETS: [usize; 6] = [0, 64, 16_384, 262_144, 1_048_576, 1_048_640];
const MESSAGE_BYTES: usize = 1_300_007;

fn fixture_message(length: usize) -> Vec<u8> {
    (0..length).map(|i| ((i * 7 + 3) % 251) as u8).collect()
}

fn unhex(text: &str) -> Vec<u8> {
    (0..text.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&text[i..i + 2], 16).unwrap())
        .collect()
}

fn reference_digest(message: &[u8]) -> [u8; 32] {
    Sha256::digest(message).into()
}

fn digest_in_uneven_updates<H: ResumableSha256>(message: &[u8]) -> [u8; 32] {
    let mut hasher = H::new();
    let mut rest = message;
    let mut step = 1;
    while !rest.is_empty() {
        let take = step.min(rest.len());
        hasher.update(&rest[..take]);
        rest = &rest[take..];
        step = step * 3 + 1;
    }
    hasher.finalize()
}

fn checkpoint_at<H: ResumableSha256>(message: &[u8], offset: usize) -> [u8; 40] {
    let mut hasher = H::new();
    hasher.update(&message[..offset]);
    hasher.checkpoint().unwrap()
}

fn resume_from<H: ResumableSha256>(checkpoint: &[u8; 40], offset: usize, rest: &[u8]) -> [u8; 32] {
    let mut hasher = H::restore(checkpoint, offset as u64).unwrap();
    hasher.update(rest);
    hasher.finalize()
}

fn matches_reference_digest<H: ResumableSha256>() {
    for length in [0, 1, 55, 56, 63, 64, 65, 119, 120, 16_384, MESSAGE_BYTES] {
        let message = fixture_message(length);
        assert_eq!(
            digest_in_uneven_updates::<H>(&message),
            reference_digest(&message),
            "{} length {length}",
            H::NAME
        );
    }
}

fn resumes_from_own_checkpoint<H: ResumableSha256>() {
    let message = fixture_message(MESSAGE_BYTES);
    for offset in CHECKPOINT_OFFSETS {
        let checkpoint = checkpoint_at::<H>(&message, offset);
        assert_eq!(
            resume_from::<H>(&checkpoint, offset, &message[offset..]),
            reference_digest(&message),
            "{} offset {offset}",
            H::NAME
        );
    }
}

fn checkpoint_survives_further_updates<H: ResumableSha256>() {
    let message = fixture_message(MESSAGE_BYTES);
    let mut hasher = H::new();
    hasher.update(&message[..262_144]);
    let checkpoint = hasher.checkpoint().unwrap();
    hasher.update(&message[262_144..]);
    assert_eq!(hasher.finalize(), reference_digest(&message));
    assert_eq!(
        resume_from::<H>(&checkpoint, 262_144, &message[262_144..]),
        reference_digest(&message)
    );
}

fn exchanges_checkpoints_with<H: ResumableSha256, Other: ResumableSha256>() {
    let message = fixture_message(MESSAGE_BYTES);
    for offset in CHECKPOINT_OFFSETS {
        let ours = checkpoint_at::<H>(&message, offset);
        let theirs = checkpoint_at::<Other>(&message, offset);
        assert_eq!(
            ours,
            theirs,
            "{} vs {} offset {offset}",
            H::NAME,
            Other::NAME
        );
        assert_eq!(
            resume_from::<Other>(&ours, offset, &message[offset..]),
            reference_digest(&message)
        );
    }
}

fn resumes_from_stock_fixture<H: ResumableSha256>() {
    let mut lines = STOCK_FIXTURE.lines();
    let stock_checkpoint: [u8; 40] = unhex(lines.next().unwrap()).try_into().unwrap();
    let stock_digest = unhex(lines.next().unwrap());
    let message = fixture_message(STOCK_FIXTURE_BYTES);
    assert_eq!(
        checkpoint_at::<H>(&message, STOCK_FIXTURE_OFFSET),
        stock_checkpoint,
        "{}",
        H::NAME
    );
    assert_eq!(
        resume_from::<H>(
            &stock_checkpoint,
            STOCK_FIXTURE_OFFSET,
            &message[STOCK_FIXTURE_OFFSET..]
        )
        .to_vec(),
        stock_digest,
        "{}",
        H::NAME
    );
}

fn refuses_checkpoint_off_block_boundary<H: ResumableSha256>() {
    for length in [1, 63, 65, 16_383] {
        let mut hasher = H::new();
        hasher.update(&fixture_message(length));
        assert_eq!(
            hasher.checkpoint(),
            Err(StateError::NotAtBlockBoundary),
            "{} length {length}",
            H::NAME
        );
    }
}

fn refuses_restore_with_partial_block_bit_count<H: ResumableSha256>() {
    let mut checkpoint = checkpoint_at::<H>(&fixture_message(64), 64);
    checkpoint[7] = 8;
    assert!(
        matches!(
            H::restore(&checkpoint, 65),
            Err(StateError::InvalidBitCount)
        ),
        "{}",
        H::NAME
    );
}

fn refuses_restore_at_an_offset_the_state_was_not_taken_at<H: ResumableSha256>() {
    let checkpoint = checkpoint_at::<H>(&fixture_message(262_144), 262_144);
    for wrong_offset in [0, 64, 262_080, 262_208, 524_288] {
        assert!(
            matches!(
                H::restore(&checkpoint, wrong_offset),
                Err(StateError::OffsetMismatch)
            ),
            "{} offset {wrong_offset}",
            H::NAME
        );
    }
    assert!(H::restore(&checkpoint, 262_144).is_ok(), "{}", H::NAME);
}

fn raw_update_matches_slice_update<H: ResumableSha256>() {
    let message = fixture_message(MESSAGE_BYTES);
    let mut hasher = H::new();
    let mut offset = 0;
    let mut step = 1;
    while offset < message.len() {
        let take = step.min(message.len() - offset);
        unsafe {
            hasher.update_raw(message[offset..].as_ptr(), take);
        }
        offset += take;
        step = step * 3 + 1;
    }
    assert_eq!(hasher.finalize(), reference_digest(&message), "{}", H::NAME);
}

fn encodes_bit_count_then_chaining_words_big_endian<H: ResumableSha256>() {
    let initial = H::new().checkpoint().unwrap();
    assert_eq!(
        initial.to_vec(),
        unhex("00000000000000006a09e667bb67ae853c6ef372a54ff53a510e527f9b05688c1f83d9ab5be0cd19"),
        "{}",
        H::NAME
    );
    let after_one_block = checkpoint_at::<H>(&fixture_message(64), 64);
    assert_eq!(&after_one_block[..8], &512u64.to_be_bytes(), "{}", H::NAME);
}

fn restores_bit_counts_beyond_four_gibibytes<H: ResumableSha256>() {
    let mut checkpoint = H::new().checkpoint().unwrap();
    let bytes: u64 = 5u64 << 30;
    let bits: u64 = bytes * 8;
    checkpoint[..8].copy_from_slice(&bits.to_be_bytes());
    let mut hasher = H::restore(&checkpoint, bytes).unwrap();
    assert_eq!(hasher.checkpoint().unwrap(), checkpoint, "{}", H::NAME);
    hasher.update(&fixture_message(128));
    assert_eq!(
        &hasher.checkpoint().unwrap()[..8],
        &(bits + 1024).to_be_bytes(),
        "{}",
        H::NAME
    );
    let mut reference = Sha2Compress::restore(&checkpoint, bytes).unwrap();
    reference.update(&fixture_message(128));
    let mut resumed = H::restore(&checkpoint, bytes).unwrap();
    resumed.update(&fixture_message(128));
    assert_eq!(resumed.finalize(), reference.finalize(), "{}", H::NAME);
}

macro_rules! state_tests {
    ($($module:ident: $hasher:ty,)*) => {$(
        mod $module {
            use super::*;

            #[test]
            fn matches_reference_digest() {
                super::matches_reference_digest::<$hasher>();
            }

            #[test]
            fn resumes_from_own_checkpoint() {
                super::resumes_from_own_checkpoint::<$hasher>();
            }

            #[test]
            fn checkpoint_survives_further_updates() {
                super::checkpoint_survives_further_updates::<$hasher>();
            }

            #[test]
            fn exchanges_checkpoints_with_every_candidate() {
                super::exchanges_checkpoints_with::<$hasher, Sha2Compress>();
                super::exchanges_checkpoints_with::<$hasher, Sha2Serialized>();
                super::exchanges_checkpoints_with::<$hasher, AwsLcContext>();
                super::exchanges_checkpoints_with::<$hasher, AwsLcBlocks>();
                super::exchanges_checkpoints_with::<$hasher, OpenSslContext>();
                super::exchanges_checkpoints_with::<$hasher, CryptogamsBlocks>();
                super::exchanges_checkpoints_with::<$hasher, DotAsmBlocks>();
            }

            #[test]
            fn refuses_restore_at_an_offset_the_state_was_not_taken_at() {
                super::refuses_restore_at_an_offset_the_state_was_not_taken_at::<$hasher>();
            }

            #[test]
            fn raw_update_matches_slice_update() {
                super::raw_update_matches_slice_update::<$hasher>();
            }

            #[test]
            fn resumes_from_stock_fixture() {
                super::resumes_from_stock_fixture::<$hasher>();
            }

            #[test]
            fn refuses_checkpoint_off_block_boundary() {
                super::refuses_checkpoint_off_block_boundary::<$hasher>();
            }

            #[test]
            fn refuses_restore_with_partial_block_bit_count() {
                super::refuses_restore_with_partial_block_bit_count::<$hasher>();
            }

            #[test]
            fn encodes_bit_count_then_chaining_words_big_endian() {
                super::encodes_bit_count_then_chaining_words_big_endian::<$hasher>();
            }

            #[test]
            fn restores_bit_counts_beyond_four_gibibytes() {
                super::restores_bit_counts_beyond_four_gibibytes::<$hasher>();
            }
        }
    )*};
}

state_tests! {
    sha2_compress: Sha2Compress,
    sha2_serialized: Sha2Serialized,
    aws_lc_context: AwsLcContext,
    aws_lc_blocks: AwsLcBlocks,
    openssl_context: OpenSslContext,
    cryptogams_blocks: CryptogamsBlocks,
    dot_asm_blocks: DotAsmBlocks,
}
