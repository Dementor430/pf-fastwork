use std::env;
use std::path::{Path, PathBuf};
use std::process::Command;

fn generate(source: &Path, script: &str, output: &Path) {
    let status = Command::new("perl")
        .arg(source.join("crypto/sha/asm").join(script))
        .arg("elf")
        .arg(output)
        .status()
        .expect("perl is required to generate the CRYPTOGAMS assembly");
    assert!(status.success(), "{script} failed");
}

fn main() {
    println!("cargo::rerun-if-env-changed=OPENSSL_SOURCE");
    println!("cargo::rerun-if-changed=src/cryptogams_cpu.c");
    let target = env::var("TARGET").unwrap();
    assert!(
        target.starts_with("x86_64") && target.contains("linux"),
        "the spike generates CRYPTOGAMS assembly for x86_64 Linux only"
    );
    let source = PathBuf::from(env::var("OPENSSL_SOURCE").expect("run inside nix-shell: OPENSSL_SOURCE is unset"));
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let sha256 = out.join("sha256-x86_64.S");
    let sha1 = out.join("sha1-x86_64.S");
    generate(&source, "sha512-x86_64.pl", &sha256);
    generate(&source, "sha1-x86_64.pl", &sha1);
    cc::Build::new()
        .file(&sha256)
        .file(&sha1)
        .file("src/cryptogams_cpu.c")
        .define("OPENSSL_ia32cap_P", "pf_spike_ia32cap")
        .define("sha256_block_data_order", "pf_spike_sha256_block_data_order")
        .define("sha1_block_data_order", "pf_spike_sha1_block_data_order")
        .compile("pf_spike_cryptogams");
}
