use std::env;
use std::fs;
use std::hint::black_box;
use std::thread;
use std::time::Instant;

use sha1::Sha1;
use sha2::{Digest, Sha256};
use sha256_spike::{
    AwsLcBlocks, AwsLcContext, CodePath, CryptogamsBlocks, DotAsmBlocks, OpenSslContext,
    ResumableSha256, Sha2Compress, Sha2Serialized, available_code_paths, aws_lc_sha1,
    aws_lc_sha256, cryptogams_sha1, cryptogams_sha256, dot_asm_sha1, dot_asm_sha256,
    force_code_path, openssl_sha1, openssl_sha256,
};

const MIB: usize = 1 << 20;
const DATA_BYTES: usize = 256 * MIB;
const STREAM_BYTES: usize = 64 * MIB;
const STREAM_REPEATS: usize = 15;
const LARGE_UPDATE: usize = 16 * MIB;
const SMALL_UPDATE: usize = 16 * 1024;
const LEAF_BYTES: usize = 16 * 1024;
const PIECE_BYTES: usize = 2 * MIB;
const REPEATS: usize = 5;
const THREAD_COUNTS: [usize; 4] = [1, 2, 4, 8];

fn random_bytes(length: usize) -> Vec<u8> {
    let mut state = 0x9e3779b97f4a7c15u64;
    let mut data = vec![0u8; length];
    for chunk in data.chunks_exact_mut(8) {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        chunk.copy_from_slice(&state.to_le_bytes());
    }
    data
}

fn megabytes_per_second(bytes: usize, repeats: usize, mut work: impl FnMut()) -> f64 {
    let mut fastest = f64::INFINITY;
    for _ in 0..repeats {
        let started = Instant::now();
        work();
        fastest = fastest.min(started.elapsed().as_secs_f64());
    }
    bytes as f64 / fastest / 1e6
}

fn stream<H: ResumableSha256>(data: &[u8], update_bytes: usize) -> f64 {
    megabytes_per_second(data.len(), STREAM_REPEATS, || {
        let mut hasher = H::new();
        for chunk in data.chunks(update_bytes) {
            hasher.update(chunk);
        }
        black_box(hasher.finalize());
    })
}

fn stream_row<H: ResumableSha256>(data: &[u8], state_access: &str) {
    println!(
        "| {} | {:.0} | {:.0} | {} |",
        H::NAME,
        stream::<H>(data, LARGE_UPDATE),
        stream::<H>(data, SMALL_UPDATE),
        state_access
    );
}

fn ring_stream(data: &[u8], update_bytes: usize) -> f64 {
    megabytes_per_second(data.len(), STREAM_REPEATS, || {
        let mut context = ring::digest::Context::new(&ring::digest::SHA256);
        for chunk in data.chunks(update_bytes) {
            context.update(chunk);
        }
        black_box(context.finish());
    })
}

fn forced_code_paths(data: &[u8]) {
    println!("\n### Forced code paths of the generated assembly, one thread, MB/s\n");
    println!(
        "| forced path | OpenSSL perlasm SHA-256 | dot-asm SHA-256 | OpenSSL perlasm SHA-1 | dot-asm SHA-1 |"
    );
    println!("|---|---|---|---|---|");
    let stream_bytes = &data[..STREAM_BYTES];
    for path in available_code_paths() {
        unsafe {
            force_code_path(path);
        }
        println!(
            "| {path:?} | {:.0} | {:.0} | {:.0} | {:.0} |",
            stream::<CryptogamsBlocks>(stream_bytes, LARGE_UPDATE),
            stream::<DotAsmBlocks>(stream_bytes, LARGE_UPDATE),
            one_shot_rate(data, PIECE_BYTES, 1, cryptogams_sha1),
            one_shot_rate(data, PIECE_BYTES, 1, dot_asm_sha1),
        );
    }
    unsafe {
        force_code_path(CodePath::Detected);
    }
}

fn sha256_streams(data: &[u8]) {
    println!("\n### Resumable whole-file SHA-256, one thread, MB/s\n");
    println!("| implementation | 16 MiB updates | 16 KiB updates | state export |");
    println!("|---|---|---|---|");
    stream_row::<Sha2Compress>(data, "public compress256 on caller-owned words");
    stream_row::<Sha2Serialized>(data, "public SerializableState");
    stream_row::<AwsLcContext>(data, "public SHA256_CTX fields");
    stream_row::<AwsLcBlocks>(data, "public SHA256_TransformBlocks on caller-owned words");
    stream_row::<OpenSslContext>(data, "SHA256_CTX fields, deprecated since OpenSSL 3.0");
    stream_row::<CryptogamsBlocks>(data, "block function on caller-owned words");
    stream_row::<DotAsmBlocks>(data, "block function on caller-owned words");
    println!(
        "| ring 0.17.14 digest::Context | {:.0} | {:.0} | none |",
        ring_stream(data, LARGE_UPDATE),
        ring_stream(data, SMALL_UPDATE)
    );
}

fn one_shot_rate<const N: usize>(
    data: &[u8],
    message_bytes: usize,
    threads: usize,
    hash: fn(&[u8]) -> [u8; N],
) -> f64 {
    let share = data.len() / threads / message_bytes * message_bytes;
    megabytes_per_second(share * threads, REPEATS, || {
        thread::scope(|scope| {
            for part in data.chunks_exact(share).take(threads) {
                scope.spawn(move || {
                    for message in part.chunks_exact(message_bytes) {
                        black_box(hash(message));
                    }
                });
            }
        });
    })
}

fn sha2_crate_sha256(data: &[u8]) -> [u8; 32] {
    Sha256::digest(data).into()
}

fn ring_sha256(data: &[u8]) -> [u8; 32] {
    ring::digest::digest(&ring::digest::SHA256, data)
        .as_ref()
        .try_into()
        .unwrap()
}

fn sha1_crate_sha1(data: &[u8]) -> [u8; 20] {
    Sha1::digest(data).into()
}

fn ring_sha1(data: &[u8]) -> [u8; 20] {
    ring::digest::digest(&ring::digest::SHA1_FOR_LEGACY_USE_ONLY, data)
        .as_ref()
        .try_into()
        .unwrap()
}

fn scaling_table<const N: usize>(
    title: &str,
    data: &[u8],
    message_bytes: usize,
    candidates: &[(&str, fn(&[u8]) -> [u8; N])],
) {
    println!("\n### {title}, MB/s\n");
    println!("| implementation | 1 thread | 2 threads | 4 threads | 8 threads |");
    println!("|---|---|---|---|---|");
    for (name, hash) in candidates {
        let rates: Vec<String> = THREAD_COUNTS
            .iter()
            .map(|&threads| format!("{:.0}", one_shot_rate(data, message_bytes, threads, *hash)))
            .collect();
        println!("| {name} | {} |", rates.join(" | "));
    }
}

fn leaves(data: &[u8]) {
    scaling_table(
        "SHA-256 of independent 16 KiB leaves",
        data,
        LEAF_BYTES,
        &[
            ("sha2 0.11.3 Sha256::digest", sha2_crate_sha256),
            ("ring 0.17.14 digest::digest", ring_sha256),
            ("aws-lc-sys 0.48.0 SHA256", aws_lc_sha256),
            (
                "openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9)",
                openssl_sha256,
            ),
            (
                "OpenSSL 3.5.9 perlasm sha256_block_data_order",
                cryptogams_sha256,
            ),
            (
                "dot-asm/cryptogams 4acc4a3 sha256_block_data_order",
                dot_asm_sha256,
            ),
        ],
    );
}

fn pieces(data: &[u8]) {
    scaling_table(
        "SHA-1 of independent 2 MiB v1 pieces",
        data,
        PIECE_BYTES,
        &[
            ("sha1 0.11.0 Sha1::digest", sha1_crate_sha1),
            ("ring 0.17.14 digest::digest", ring_sha1),
            ("aws-lc-sys 0.48.0 SHA1", aws_lc_sha1),
            (
                "openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9)",
                openssl_sha1,
            ),
            (
                "OpenSSL 3.5.9 perlasm sha1_block_data_order",
                cryptogams_sha1,
            ),
            (
                "dot-asm/cryptogams 4acc4a3 sha1_block_data_order (scalar only)",
                dot_asm_sha1,
            ),
        ],
    );
}

fn describe_cpu() {
    let cpuinfo = fs::read_to_string("/proc/cpuinfo").unwrap_or_default();
    let field = |name: &str| {
        cpuinfo
            .lines()
            .find(|line| line.starts_with(name))
            .and_then(|line| line.split(':').nth(1))
            .unwrap_or("unknown")
            .trim()
            .to_string()
    };
    let flags = field("flags");
    let has = |flag: &str| {
        if flags.split_whitespace().any(|present| present == flag) {
            "yes"
        } else {
            "no"
        }
    };
    println!("CPU: {}", field("model name"));
    println!(
        "sha_ni: {}, avx2: {}, bmi2: {}, avx512f: {}",
        has("sha_ni"),
        has("avx2"),
        has("bmi2"),
        has("avx512f")
    );
    println!(
        "logical CPUs: {}",
        thread::available_parallelism().map_or(0, |count| count.get())
    );
    println!(
        "build: {}",
        env::var("BENCH_LABEL").unwrap_or_else(|_| "default RUSTFLAGS".to_string())
    );
    println!(
        "runtime detection: sha {}, avx2 {}, bmi2 {}",
        is_x86_feature_detected!("sha"),
        is_x86_feature_detected!("avx2"),
        is_x86_feature_detected!("bmi2")
    );
    println!(
        "streams: best of {STREAM_REPEATS} runs over {} MiB; leaves and pieces: best of {REPEATS} runs over {} MiB",
        STREAM_BYTES / MIB,
        DATA_BYTES / MIB
    );
    let kernel = fs::read_to_string("/proc/sys/kernel/osrelease").unwrap_or_default();
    println!("kernel: {}", kernel.trim());
    println!("provisional, machine shared");
}

fn main() {
    let sections: Vec<String> = env::args().skip(1).collect();
    let wanted =
        |section: &str| sections.is_empty() || sections.iter().any(|chosen| chosen == section);
    describe_cpu();
    let data = random_bytes(DATA_BYTES);
    if wanted("stream") {
        sha256_streams(&data[..STREAM_BYTES]);
    }
    if wanted("leaves") {
        leaves(&data);
    }
    if wanted("pieces") {
        pieces(&data);
    }
    if wanted("paths") {
        forced_code_paths(&data);
    }
}
