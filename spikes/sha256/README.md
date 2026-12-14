# SHA-256 implementation spike (issue #3)

Which SHA-256 goes under the resumable whole-file hash, the 16 KiB leaves and the SHA-1 pieces. Spike code: it measures and proves state compatibility, it is not the production core.

## Reproduce

From the repository root:

```
nix-shell --run spikes/sha256/reproduce.sh
```

This runs the Rust tests, runs them again under `qemu-x86_64 -cpu max` to exercise the SHA-NI paths, runs the native benchmark twice (default flags and `target-cpu=native`), builds the PyO3 module with maturin into `spikes/sha256/.venv`, runs the tests against stock `pirateface==0.3.0` and runs the Python benchmark. It needs x86_64 Linux and makes no network requests beyond fetching packages.

## Results

CPU: Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz. SHA-NI: absent (no `sha_ni` flag; runtime detection `sha false, avx2 true, bmi2 true`). 16 logical CPUs. rustc 1.99.1, release profile with fat LTO, OpenSSL 3.5.9, CPython 3.13.15.

Every number is **provisional, machine shared**: other CPU-heavy jobs ran on this machine during every run. Rates are 1e6 bytes per second, best of 15 runs over 64 MiB for streams and best of 5 runs over 256 MiB for leaves and pieces.

#### Resumable whole-file SHA-256, one thread, MB/s

| implementation | 16 MiB updates | 16 KiB updates | state export |
|---|---|---|---|
| sha2 0.11.3 compress256 | 228 | 236 | public compress256 on caller-owned words |
| sha2 0.11.3 serialize | 234 | 231 | public SerializableState |
| aws-lc-sys 0.48.0 SHA256_CTX | 423 | 413 | public SHA256_CTX fields |
| aws-lc-sys 0.48.0 SHA256_TransformBlocks | 426 | 439 | public SHA256_TransformBlocks on caller-owned words |
| openssl-sys 0.9.118 SHA256_CTX (deprecated in OpenSSL 3) | 468 | 457 | SHA256_CTX fields, deprecated since OpenSSL 3.0 |
| OpenSSL 3.5.9 sha256_block_data_order (generated CRYPTOGAMS asm) | 477 | 477 | block function on caller-owned words |
| ring 0.17.14 digest::Context | 403 | 368 | none |

Across the four runs made while developing the spike the 16 MiB figures ranged: sha2 228 to 242, aws-lc 356 to 439, ring 272 to 461, OpenSSL `SHA256_CTX` 380 to 536, generated CRYPTOGAMS assembly 347 to 513. In three of the four runs both OpenSSL-derived rows were ahead of aws-lc and ring; in the noisiest run they were not. The spread is contention, not the code, so the ordering needs the quiet rerun.

The same two sha2 rows built with `RUSTFLAGS="-C target-cpu=native"` (assembly candidates do not change with this flag):

| implementation | 16 MiB updates | 16 KiB updates | state export |
|---|---|---|---|
| sha2 0.11.3 compress256 | 315 | 253 | public compress256 on caller-owned words |
| sha2 0.11.3 serialize | 272 | 315 | public SerializableState |

#### SHA-256 of independent 16 KiB leaves, MB/s

| implementation | 1 thread | 2 threads | 4 threads | 8 threads |
|---|---|---|---|---|
| sha2 0.11.3 Sha256::digest | 216 | 399 | 647 | 1075 |
| ring 0.17.14 digest::digest | 408 | 721 | 1171 | 2101 |
| aws-lc-sys 0.48.0 SHA256 | 376 | 778 | 1282 | 2064 |
| openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9) | 447 | 792 | 1361 | 2051 |
| OpenSSL 3.5.9 sha256_block_data_order (generated CRYPTOGAMS asm) | 414 | 810 | 1429 | 2387 |

#### SHA-1 of independent 2 MiB v1 pieces, MB/s

| implementation | 1 thread | 2 threads | 4 threads | 8 threads |
|---|---|---|---|---|
| sha1 0.11.0 Sha1::digest | 579 | 1031 | 1911 | 2797 |
| ring 0.17.14 digest::digest | 429 | 807 | 1504 | 2388 |
| aws-lc-sys 0.48.0 SHA1 | 947 | 1782 | 3311 | 4917 |
| openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9) | 924 | 1933 | 2989 | 3965 |
| OpenSSL 3.5.9 sha1_block_data_order (generated CRYPTOGAMS asm) | 1022 | 1323 | 3212 | 5055 |
   Compiling openssl-sys v0.9.118
   Compiling sha256-spike v0.0.0 (/home/lars/pirateface/pf-fastwork/.claude/worktrees/agent-a086bd02ac63dbe10/spikes/sha256)
    Finished `release` profile [optimized] target(s) in 15.51s
     Running `target/native/release/bench stream`

#### Through the Python boundary (PyO3 0.30.1, CPython 3.13.15 with the GIL)

| implementation | 16 MiB updates | 16 KiB updates | two threads take |
|---|---|---|---|
| hashlib.sha256 (OpenSSL via CPython) | 420 | 402 | 1.10x one |
| resumablesha256 1.0 (stock, copies to bytes) | 154 | 127 | 2.14x one |
| PyO3 sha2-compress | 203 | 209 | 1.06x one |
| PyO3 sha2-serialize | 210 | 209 | 1.04x one |
| PyO3 aws-lc-context | 395 | 370 | 1.20x one |
| PyO3 aws-lc-blocks | 342 | 329 | 1.04x one |
| PyO3 openssl-context | 425 | 368 | 1.22x one |
| PyO3 cryptogams-blocks | 398 | 434 | 1.01x one |
| hashlib.sha1 (OpenSSL via CPython) | 902 | 919 | 1.05x one |

## Findings

### State export and stock compatibility

Stock keeps the whole-file hash in `resumablesha256` 1.0, which pickles B-Con's C context as raw native-endian bytes (`@64sI4xQ8I`: 64-byte block buffer, buffered length, bit count, eight chaining words; 112 bytes). `pirateface/work/resumable_hash.py` never stores that. It stores `struct ">Q8I"`: the bit count and the eight chaining words, big-endian, 40 bytes, hex-encoded in `partial["sha256"]` of the files checkpoint.

Where stock takes it: `hybrid._hash_file` calls `on_piece` each time a piece fills, `work/build.py` then calls `stream.sha.checkpoint()`. Offsets are therefore always multiples of the piece length, which is a power of two of at least 256 KiB (`MIN_EXP = 18`), so always 64-byte aligned. The final piece boundary of a file is skipped (`offset >= size`), the state is written to disk at most every 5 seconds, and only when hashing with one thread. `checkpoint()` raises `ValueError` off a 64-byte boundary; `restore` requires 40 bytes and `bits == offset * 8`; `checkpoint.load_files` additionally requires `0 < offset < size` and `offset % plen == 0`.

| candidate | state export through a supported API | interchangeable with stock |
|---|---|---|
| sha2 0.11.3 `block_api::compress256` | yes: caller owns the eight words, the crate only compresses | yes, tested |
| sha2 0.11.3 `SerializableState` | yes: documented `serialize`/`deserialize`; layout is 8 little-endian words, block count, then the block buffer, so it needs converting | yes, tested |
| aws-lc-sys 0.48.0 `SHA256_TransformBlocks` | yes: public in `openssl/sha.h`, not deprecated, caller owns the words | yes, tested |
| aws-lc-sys 0.48.0 `SHA256_CTX` fields | yes: public struct in the generated bindings (`h`, `Nl`, `Nh`, `num`). `SHA256_get_state`/`SHA256_Init_from_state` exist but live in an internal header and are not in the bindings | yes, tested |
| openssl-sys 0.9.118 `SHA256_CTX` fields | only through `SHA256_Init/Update/Final`, deprecated since OpenSSL 3.0 and absent from no-deprecated builds. OpenSSL 3.5.9 has no EVP state export; `EVP_MD_CTX_serialize` exists on OpenSSL master only and its format is declared opaque and not portable across versions | yes, tested |
| OpenSSL 3.5.9 `sha256_block_data_order` generated from `crypto/sha/asm/sha512-x86_64.pl` | yes in the sense that the caller owns the words; the block function is an internal symbol, so it has to be built from the perlasm source rather than linked from libcrypto | yes, tested |
| ring 0.17.14 `digest::Context` | no: private fields, `Clone` only | not possible |

What the tests prove (`tests/state.rs`, 54 tests, and `tests/test_stock_interchange.py`, 140 tests against pirateface 0.3.0 and resumablesha256 1.0): for each of the six exporting candidates, export mid-stream then restore then finish equals the one-shot digest; the 40 state bytes are identical to stock's at 64, 16384, 262144, 1048576 and 1048640 bytes; a candidate finishes from a stock state and stock finishes from a candidate state with the same digest; the state can alternate between stock and the candidate at every 256 KiB boundary; bit counts beyond 4 GiB survive; checkpointing off a block boundary is refused with the same error text as stock. `tests/fixtures/stock_checkpoint.txt` was produced by stock and the Python test asserts stock still produces it.

### What each candidate uses on other CPUs (from source, not measured here)

| candidate | x86_64 with SHA-NI | x86_64 without | aarch64 with SHA2 extension | selection |
|---|---|---|---|---|
| sha2 0.11.3, sha1 0.11.0 | `x86-sha` intrinsics | portable Rust | `aarch64-sha2` intrinsics | runtime, `cpufeatures`; can be forced with `--cfg sha2_256_backend` |
| ring 0.17.14 | `sha256_block_data_order_hw` | AVX on Intel, else SSSE3, else C | `sha256_block_data_order_hw` | runtime |
| aws-lc-sys 0.48.0 | `sha256_block_data_order_hw` | AVX on Intel, else SSSE3, else C; no AVX2 path for SHA-256 | `sha256_hw` when `CRYPTO_is_ARMv8_SHA256_capable` | runtime |
| OpenSSL 3.5.9 perlasm | `shaext` path | AVX2+BMI1+BMI2, else AVX on Intel, else SSSE3 | `sha512-armv8.pl` checks `ARMV8_SHA256`, else NEON | runtime, through `OPENSSL_ia32cap_P` / `OPENSSL_armcap_P` |

The AVX2 path is the whole difference on the reference CPU: only OpenSSL's routine has one for SHA-256. There is no legitimate way to measure SHA-NI speed on this box. `reproduce.sh` does run both Rust test suites under `qemu-x86_64 -cpu max`, where runtime detection reports `sha true`, which shows the SHA-NI paths of every candidate keep the state encoding (61 tests pass). Emulation says nothing about speed.

### Licence and wheel builds

| candidate | licence | Linux x86_64/aarch64, macOS, Windows wheels |
|---|---|---|
| sha2, sha1 | MIT OR Apache-2.0 | pure Rust, nothing extra |
| ring | Apache-2.0 AND ISC | C compiler; ruled out by the missing state export |
| aws-lc-sys | ISC AND (Apache-2.0 OR ISC) and further permissive terms, see the crate | C compiler everywhere; pregenerated bindings for Linux gnu/musl, macOS and Windows MSVC on both architectures; Windows needs NASM or the `prebuilt-nasm` feature; built here in about 30 s |
| openssl-sys | MIT (crate), Apache-2.0 (OpenSSL) | a wheel cannot rely on system libcrypto, so `vendored`: perl and make everywhere, perl and NASM on Windows, and the API in use is deprecated |
| generated CRYPTOGAMS assembly | Apache-2.0 (OpenSSL 3 perlasm) | a C compiler as assembler plus one pregenerated file per flavour (`elf`, `macosx`, `nasm` or `mingw64`; `linux64`, `ios64`, `win64` for aarch64). The spike generates the x86_64 ELF flavour at build time from the pinned nixpkgs OpenSSL source and nothing else |

### Python boundary

Checked against current PyO3 (0.30.1) and maturin (1.15.0 pinned in nixpkgs, 1.16.0 current) docs through context7 and against the crate source:

- `Python::detach` is the current name for releasing the GIL (`allow_threads` was renamed).
- `PyBuffer::<u8>::get` takes any object with the buffer protocol. The spike borrows the exported memory as a slice for the duration of `update`, without copying, for `bytes`, `bytearray` and `memoryview`; strided views are refused. Holding the export keeps a `bytearray` from being resized. Under `abi3` `PyBuffer` needs Python 3.11 or newer.
- Free-threaded Python: since PyO3 0.28 a module is declared free-thread safe by default. There is no limited API for 3.13t and 3.14t, so those need version-specific wheels next to an `abi3` wheel; maturin documents `abi3t` from Python 3.15. `detach` is still wanted there. Building the spike for 3.13t was tried once and failed while creating the uv environment inside nix-shell, so nothing was measured on a free-threaded build.

### Recommendation

1. **Whole-file resumable hash**: keep the state in Rust (eight words, byte count, one pending block, about 60 lines in `src/blocks.rs`) and treat the library as a block function only. That makes state export independent of any library's API and is what makes every candidate interchangeable with stock. For the block function on x86_64 use OpenSSL's CRYPTOGAMS `sha256_block_data_order`, vendored as pregenerated assembly: it is the only candidate with an AVX2 path and the only one that reached 450 MB/s here (477 in the reproduce run, 347 to 513 across runs). On every other target use `sha2::block_api::compress256`, which picks SHA-NI or the ARMv8 extension at runtime.
2. **16 KiB leaves and SHA-1 pieces**: the same route. Leaves use the same block function. SHA-1 wants OpenSSL-class assembly too: about 950 to 1070 MB/s for aws-lc and OpenSSL against 579 for the sha1 crate and 429 for ring. Leaves scale to about 2.1 to 2.4 GB/s on eight threads with every assembly candidate.
3. **If vendoring assembly is not wanted**: `aws-lc-sys` (`SHA256_TransformBlocks` and `SHA1`) is the supported-API fallback. It gives SHA-1 at full speed and SHA-256 at 356 to 439 MB/s, which misses the 450 target on CPUs without SHA-NI.
4. **Language**: nothing measured argues against Rust. All hot loops are assembly either way, the PyO3 boundary costs nothing measurable beyond noise, and two threads take 1.01x to 1.22x the time of one against 2.14x for stock.

Open points: the whole-file hash is one serial stream, so about 450 to 500 MB/s is the ceiling per file on CPUs without SHA-NI and the 450 target has no headroom there. Vendoring Apache-2.0 assembly into an MIT project needs the owner's agreement.
