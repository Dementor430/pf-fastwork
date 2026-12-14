mod support;

use pf_fastwork_core::{ForeignBytes, available_backends};
use support::{hex, known_answers, patterned_message};

#[test]
fn streamed_sha1_matches_known_answers_in_one_update() {
    for backend in available_backends() {
        for answer in known_answers() {
            let mut stream = backend.sha1_stream.begin();
            stream.update(&answer.message);
            assert_eq!(hex(&stream.finish()), answer.sha1, "{}", backend.name);
        }
    }
}

#[test]
fn streamed_sha1_over_any_split_equals_the_one_shot_digest() {
    let message = patterned_message(300_007);
    for backend in available_backends() {
        let expected = backend.sha1.digest(&message);
        for step in [1usize, 63, 64, 65, 4096, 16_384, 100_000, 300_007] {
            if step == 1 && message.len() > 5000 {
                let mut stream = backend.sha1_stream.begin();
                for byte in &message[..5000] {
                    stream.update(std::slice::from_ref(byte));
                }
                assert_eq!(stream.finish(), backend.sha1.digest(&message[..5000]));
                continue;
            }
            let mut stream = backend.sha1_stream.begin();
            for part in message.chunks(step) {
                stream.update_foreign(ForeignBytes::from_slice(part));
            }
            assert_eq!(stream.finish(), expected, "{} step {step}", backend.name);
        }
    }
}

#[test]
fn streams_are_independent_of_each_other() {
    for backend in available_backends() {
        let mut first = backend.sha1_stream.begin();
        let mut second = backend.sha1_stream.begin();
        first.update(b"ab");
        second.update(b"other bytes");
        first.update(b"c");
        assert_eq!(
            hex(&first.finish()),
            "a9993e364706816aba3e25717850c26c9cd0d89d"
        );
        assert_eq!(second.finish(), backend.sha1.digest(b"other bytes"));
    }
}

#[test]
fn an_untouched_stream_has_the_empty_digest() {
    for backend in available_backends() {
        assert_eq!(
            hex(&backend.sha1_stream.begin().finish()),
            "da39a3ee5e6b4b0d3255bfef95601890afd80709"
        );
    }
}
