use sha1::Sha1;
use sha2::{Digest, Sha256};
use sha256_spike::{
    aws_lc_sha1, aws_lc_sha256, cryptogams_sha1, cryptogams_sha256, dot_asm_sha1, dot_asm_sha256,
    openssl_sha1, openssl_sha256,
};

const LENGTHS: [usize; 10] = [0, 1, 55, 56, 63, 64, 65, 16_384, 262_144, 300_007];

fn message(length: usize) -> Vec<u8> {
    (0..length).map(|i| ((i * 13 + 5) % 253) as u8).collect()
}

fn agrees_on_sha256(candidate: fn(&[u8]) -> [u8; 32]) {
    for length in LENGTHS {
        let data = message(length);
        let expected: [u8; 32] = Sha256::digest(&data).into();
        assert_eq!(candidate(&data), expected, "length {length}");
    }
}

fn agrees_on_sha1(candidate: fn(&[u8]) -> [u8; 20]) {
    for length in LENGTHS {
        let data = message(length);
        let expected: [u8; 20] = Sha1::digest(&data).into();
        assert_eq!(candidate(&data), expected, "length {length}");
    }
}

#[test]
fn sha2_crate_matches_the_nist_abc_vector() {
    let expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
    let digest: [u8; 32] = Sha256::digest(b"abc").into();
    let hex: String = digest.iter().map(|byte| format!("{byte:02x}")).collect();
    assert_eq!(hex, expected);
}

#[test]
fn aws_lc_sha256_agrees_with_sha2_crate() {
    agrees_on_sha256(aws_lc_sha256);
}

#[test]
fn openssl_sha256_agrees_with_sha2_crate() {
    agrees_on_sha256(openssl_sha256);
}

#[test]
fn cryptogams_sha256_agrees_with_sha2_crate() {
    agrees_on_sha256(cryptogams_sha256);
}

#[test]
fn aws_lc_sha1_agrees_with_sha1_crate() {
    agrees_on_sha1(aws_lc_sha1);
}

#[test]
fn openssl_sha1_agrees_with_sha1_crate() {
    agrees_on_sha1(openssl_sha1);
}

#[test]
fn cryptogams_sha1_agrees_with_sha1_crate() {
    agrees_on_sha1(cryptogams_sha1);
}

#[test]
fn dot_asm_sha256_agrees_with_sha2_crate() {
    agrees_on_sha256(dot_asm_sha256);
}

#[test]
fn dot_asm_sha1_agrees_with_sha1_crate() {
    agrees_on_sha1(dot_asm_sha1);
}
