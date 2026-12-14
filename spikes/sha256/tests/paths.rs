use sha1::Sha1;
use sha2::{Digest, Sha256};
use sha256_spike::{
    CodePath, available_code_paths, cryptogams_sha1, cryptogams_sha256, dot_asm_sha256,
    force_code_path,
};

fn message() -> Vec<u8> {
    (0..1_300_007usize)
        .map(|i| ((i * 11 + 1) % 241) as u8)
        .collect()
}

#[test]
fn every_forced_code_path_produces_the_reference_digests() {
    let data = message();
    let sha256: [u8; 32] = Sha256::digest(&data).into();
    let sha1: [u8; 20] = Sha1::digest(&data).into();
    let paths = available_code_paths();
    assert!(paths.contains(&CodePath::Scalar));
    assert_eq!(paths[0], CodePath::Detected);
    for path in paths {
        unsafe {
            force_code_path(path);
        }
        assert_eq!(cryptogams_sha256(&data), sha256, "OpenSSL perlasm {path:?}");
        assert_eq!(dot_asm_sha256(&data), sha256, "dot-asm {path:?}");
        assert_eq!(
            cryptogams_sha1(&data),
            sha1,
            "OpenSSL perlasm SHA-1 {path:?}"
        );
    }
}
