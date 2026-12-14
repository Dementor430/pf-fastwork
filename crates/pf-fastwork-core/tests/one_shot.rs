mod support;

use pf_fastwork_core::{ResumableSha256, available_backends};
use support::{hex, known_answers, patterned_message};

const LENGTHS_AROUND_COPY_CHUNKS: [usize; 12] = [
    0, 1, 55, 56, 64, 4095, 4096, 4097, 8191, 8192, 16_384, 2_097_153,
];

#[test]
fn sha256_matches_known_answers() {
    for backend in available_backends() {
        for answer in known_answers() {
            assert_eq!(
                hex(&backend.sha256.digest(&answer.message)),
                answer.sha256,
                "{}",
                backend.name
            );
        }
    }
}

#[test]
fn sha1_matches_known_answers() {
    for backend in available_backends() {
        for answer in known_answers() {
            assert_eq!(
                hex(&backend.sha1.digest(&answer.message)),
                answer.sha1,
                "{}",
                backend.name
            );
        }
    }
}

#[test]
fn raw_digests_equal_slice_digests() {
    let message = patterned_message(2_097_153);
    for backend in available_backends() {
        for length in LENGTHS_AROUND_COPY_CHUNKS {
            let data = &message[..length];
            let (sha256, sha1) = unsafe {
                (
                    backend.sha256.digest_raw(data.as_ptr(), length),
                    backend.sha1.digest_raw(data.as_ptr(), length),
                )
            };
            assert_eq!(
                sha256,
                backend.sha256.digest(data),
                "{} length {length}",
                backend.name
            );
            assert_eq!(
                sha1,
                backend.sha1.digest(data),
                "{} length {length}",
                backend.name
            );
        }
    }
}

#[test]
fn backends_agree_with_each_other_and_with_the_resumable_hash() {
    let message = patterned_message(2_097_153);
    let reference = &available_backends()[0];
    for backend in available_backends() {
        for length in LENGTHS_AROUND_COPY_CHUNKS {
            let data = &message[..length];
            let mut resumable = ResumableSha256::new(backend.sha256_compression);
            resumable.update(data);
            assert_eq!(backend.sha256.digest(data), reference.sha256.digest(data));
            assert_eq!(backend.sha256.digest(data), resumable.digest());
            assert_eq!(backend.sha1.digest(data), reference.sha1.digest(data));
        }
    }
}
