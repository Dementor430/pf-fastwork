use pf_fastwork_core::{available_backends, backend_named, preferred_backend};

#[test]
fn backends_are_listed_by_preference_with_the_portable_one_last() {
    let names: Vec<&str> = available_backends()
        .iter()
        .map(|backend| backend.name)
        .collect();
    if cfg!(feature = "aws-lc") {
        assert_eq!(names, ["aws-lc", "rust-crypto"]);
    } else {
        assert_eq!(names, ["rust-crypto"]);
    }
    assert_eq!(preferred_backend().name, names[0]);
}

#[test]
fn backends_are_found_by_name() {
    for backend in available_backends() {
        assert_eq!(backend_named(backend.name).unwrap().name, backend.name);
    }
    assert!(backend_named("openssl").is_none());
}

#[test]
fn sha_extension_is_detected_when_the_environment_expects_it() {
    if std::env::var_os("PF_EXPECT_SHA_EXTENSION").is_none() {
        return;
    }
    #[cfg(target_arch = "x86_64")]
    assert!(std::arch::is_x86_feature_detected!("sha"));
    #[cfg(target_arch = "aarch64")]
    assert!(std::arch::is_aarch64_feature_detected!("sha2"));
}
