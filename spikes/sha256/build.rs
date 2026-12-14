use std::env;
use std::path::{Path, PathBuf};
use std::process::Command;

fn generate(script: &Path, arguments: &[&str], output: &Path) {
    let status = Command::new("perl")
        .arg(script)
        .args(arguments)
        .arg(output)
        .status()
        .expect("perl is required to generate the CRYPTOGAMS assembly");
    assert!(status.success(), "{} failed", script.display());
}

fn source(variable: &str) -> PathBuf {
    println!("cargo::rerun-if-env-changed={variable}");
    PathBuf::from(
        env::var(variable).unwrap_or_else(|_| panic!("run inside nix-shell: {variable} is unset")),
    )
}

fn assemble(library: &str, prefix: &str, sha256: &Path, sha1: &Path) {
    cc::Build::new()
        .file(sha256)
        .file(sha1)
        .define("OPENSSL_ia32cap_P", format!("{prefix}_ia32cap").as_str())
        .define(
            "sha256_block_data_order",
            format!("{prefix}_sha256_block").as_str(),
        )
        .define(
            "sha1_block_data_order",
            format!("{prefix}_sha1_block").as_str(),
        )
        .compile(library);
}

fn main() {
    println!("cargo::rerun-if-changed=src/cryptogams_cpu.c");
    let target = env::var("TARGET").unwrap();
    assert!(
        target.starts_with("x86_64") && target.contains("linux"),
        "the spike generates CRYPTOGAMS assembly for x86_64 Linux only"
    );
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());

    let openssl = source("OPENSSL_SOURCE").join("crypto/sha/asm");
    let openssl_sha256 = out.join("openssl-sha256-x86_64.S");
    let openssl_sha1 = out.join("openssl-sha1-x86_64.S");
    generate(&openssl.join("sha512-x86_64.pl"), &["elf"], &openssl_sha256);
    generate(&openssl.join("sha1-x86_64.pl"), &["elf"], &openssl_sha1);
    assemble(
        "pf_spike_openssl_asm",
        "pf_spike_openssl",
        &openssl_sha256,
        &openssl_sha1,
    );

    let dot_asm = source("CRYPTOGAMS_SOURCE").join("x86_64");
    let dot_asm_sha256 = out.join("dotasm-sha256-x86_64.S");
    let dot_asm_sha1 = out.join("dotasm-sha1-x86_64.S");
    generate(&dot_asm.join("sha512-x86_64.pl"), &["elf"], &dot_asm_sha256);
    generate(&dot_asm.join("sha1-x86_64.pl"), &[], &dot_asm_sha1);
    assemble(
        "pf_spike_dotasm_asm",
        "pf_spike_dotasm",
        &dot_asm_sha256,
        &dot_asm_sha1,
    );

    cc::Build::new()
        .file("src/cryptogams_cpu.c")
        .compile("pf_spike_cryptogams_cpu");
}
