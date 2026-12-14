# SHA-256 implementation spike (issue #3)

Which SHA-256 goes under the resumable whole-file hash, the 16 KiB leaves and the SHA-1 pieces. Spike code: it measures and proves state compatibility, it is not the production core.

## Reproduce

From the repository root:

```
nix-shell --run spikes/sha256/reproduce.sh
```

This checks formatting, runs the Rust tests, runs them again under `qemu-x86_64 -cpu max` to exercise the SHA-NI paths, runs the native benchmark twice (default flags and `target-cpu=native`), builds the PyO3 module with maturin into `spikes/sha256/.venv`, runs the tests against stock `pirateface==0.3.0` and runs the Python benchmark. It needs x86_64 Linux, takes about seven minutes and makes no network requests beyond fetching packages. `cargo run --release --bin bench -- paths` runs the forced code path comparison alone.

## Results

CPU: Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz, 16 logical CPUs. SHA-NI: absent (no `sha_ni` flag; runtime detection `sha false, avx2 true, bmi2 true`). The machine is WSL2 (kernel 6.6.87.2-microsoft-standard-WSL2), not bare metal. rustc 1.99.1, release profile with fat LTO, OpenSSL 3.5.9, CPython 3.13.15.

**Every table below is provisional.** The machine was shared with other jobs; an earlier run of the same binary under heavier load gave figures 10 to 30% lower and a less stable ordering. The project manager posts the quiet-machine rerun, and that rerun, not these tables, decides. Rates are 1e6 bytes per second, best of 15 runs over 64 MiB for streams and best of 5 runs over 256 MiB for leaves and pieces.

#### Resumable whole-file SHA-256, one thread, MB/s (provisional)

| implementation | 16 MiB updates | 16 KiB updates | state export |
|---|---|---|---|
| sha2 0.11.3 compress256 | 240 | 249 | public compress256 on caller-owned words |
| sha2 0.11.3 serialize | 250 | 245 | public SerializableState |
| aws-lc-sys 0.48.0 SHA256_CTX | 427 | 452 | public SHA256_CTX fields |
| aws-lc-sys 0.48.0 SHA256_TransformBlocks | 456 | 451 | public SHA256_TransformBlocks on caller-owned words |
| openssl-sys 0.9.118 SHA256_CTX (deprecated in OpenSSL 3) | 513 | 515 | SHA256_CTX fields, deprecated since OpenSSL 3.0 |
| OpenSSL 3.5.9 perlasm sha256_block_data_order | 518 | 511 | block function on caller-owned words |
| dot-asm/cryptogams 4acc4a3 sha256_block_data_order | 522 | 505 | block function on caller-owned words |
| ring 0.17.14 digest::Context | 431 | 441 | none |

The two sha2 rows built with `RUSTFLAGS="-C target-cpu=native"` (provisional; the assembly candidates do not change with this flag):

| implementation | 16 MiB updates | 16 KiB updates | state export |
|---|---|---|---|
| sha2 0.11.3 compress256 | 343 | 341 | public compress256 on caller-owned words |
| sha2 0.11.3 serialize | 337 | 338 | public SerializableState |

#### Forced code paths of the generated assembly, one thread, MB/s (provisional)

`bench paths` overrides the capability word the perlasm dispatch reads, so one routine is measured on each of its paths on the same CPU. SHA-256 is the 16 MiB stream, SHA-1 is 2 MiB pieces.

| forced path | OpenSSL perlasm SHA-256 | dot-asm SHA-256 | OpenSSL perlasm SHA-1 | dot-asm SHA-1 |
|---|---|---|---|---|
| Detected | 518 | 528 | 1113 | 667 |
| Avx2 | 518 | 516 | 1101 | 666 |
| Avx | 461 | 453 | 995 | 646 |
| Ssse3 | 431 | 424 | 952 | 634 |
| Scalar | 350 | 350 | 719 | 624 |

AVX2 buys about 12 to 13% over the AVX path of the same routine (518 against 461). aws-lc and ring stop at AVX for SHA-256 and land where the forced AVX path lands (456 and 431 to 461). The dot-asm SHA-1 has a single scalar path, so forcing changes nothing there.

#### SHA-256 of independent 16 KiB leaves, MB/s (provisional)

| implementation | 1 thread | 2 threads | 4 threads | 8 threads |
|---|---|---|---|---|
| sha2 0.11.3 Sha256::digest | 247 | 475 | 798 | 1245 |
| ring 0.17.14 digest::digest | 414 | 756 | 1307 | 2144 |
| aws-lc-sys 0.48.0 SHA256 | 392 | 790 | 1468 | 2126 |
| openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9) | 467 | 930 | 1630 | 2561 |
| OpenSSL 3.5.9 perlasm sha256_block_data_order | 494 | 945 | 1626 | 2556 |
| dot-asm/cryptogams 4acc4a3 sha256_block_data_order | 492 | 885 | 1614 | 2298 |

#### SHA-1 of independent 2 MiB v1 pieces, MB/s (provisional)

| implementation | 1 thread | 2 threads | 4 threads | 8 threads |
|---|---|---|---|---|
| sha1 0.11.0 Sha1::digest | 621 | 1152 | 1691 | 2517 |
| ring 0.17.14 digest::digest | 452 | 902 | 1379 | 2190 |
| aws-lc-sys 0.48.0 SHA1 | 975 | 2018 | 3564 | 4923 |
| openssl-sys 0.9.118 EVP_Q_digest (OpenSSL 3.5.9) | 1015 | 2080 | 3397 | 5544 |
| OpenSSL 3.5.9 perlasm sha1_block_data_order | 1036 | 1970 | 4022 | 5020 |
| dot-asm/cryptogams 4acc4a3 sha1_block_data_order (scalar only) | 657 | 1313 | 2281 | 3676 |

#### Through the Python boundary, PyO3 0.30.1, CPython 3.13.15 with the GIL (provisional)

| implementation | 16 MiB updates | 16 KiB updates | two threads take |
|---|---|---|---|
| hashlib.sha256 (OpenSSL via CPython) | 501 | 512 | 1.04x one |
| resumablesha256 1.0 (stock, copies to bytes) | 195 | 186 | 2.01x one |
| PyO3 sha2-compress | 253 | 249 | 1.04x one |
| PyO3 sha2-serialize | 251 | 250 | 1.02x one |
| PyO3 aws-lc-context | 456 | 448 | 1.02x one |
| PyO3 aws-lc-blocks | 448 | 436 | 1.06x one |
| PyO3 openssl-context | 507 | 501 | 1.07x one |
| PyO3 openssl-perlasm-blocks | 499 | 513 | 1.05x one |
| PyO3 dot-asm-blocks | 504 | 507 | 1.06x one |
| hashlib.sha1 (OpenSSL via CPython) | 1103 | 1101 | 1.02x one |

## Findings

### State export and stock compatibility

Stock keeps the whole-file hash in `resumablesha256` 1.0, which pickles B-Con's C context as raw native-endian bytes (`@64sI4xQ8I`: 64-byte block buffer, buffered length, bit count, eight chaining words; 112 bytes). `pirateface/work/resumable_hash.py` never stores that. It stores `struct ">Q8I"`: the bit count and the eight chaining words, big-endian, 40 bytes, hex-encoded in `partial["sha256"]` of the files checkpoint.

Where stock takes it: `hybrid._hash_file` calls `on_piece` each time a piece fills, `work/build.py` then calls `stream.sha.checkpoint()`. Offsets are therefore always multiples of the piece length, which is a power of two of at least 256 KiB (`MIN_EXP = 18`), so always 64-byte aligned. The final piece boundary of a file is skipped (`offset >= size`), the state is written to disk at most every 5 seconds, and only when hashing with one thread. `checkpoint()` raises `ValueError` off a 64-byte boundary. `restore(state, expected_size)` requires 40 bytes, an aligned `expected_size` and `bits == expected_size * 8`; `checkpoint.load_files` additionally requires `0 < offset < size` and `offset % plen == 0`.

| candidate | state export through a supported API | interchangeable with stock |
|---|---|---|
| sha2 0.11.3 `block_api::compress256` | yes: caller owns the eight words, the crate only compresses | yes, tested |
| sha2 0.11.3 `SerializableState` | yes: documented `serialize`/`deserialize`; layout is 8 little-endian words, block count, then the block buffer, so it needs converting | yes, tested |
| aws-lc-sys 0.48.0 `SHA256_TransformBlocks` | yes: public in `openssl/sha.h`, not deprecated, caller owns the words | yes, tested |
| aws-lc-sys 0.48.0 `SHA256_CTX` fields | yes: public struct in the generated bindings (`h`, `Nl`, `Nh`, `num`). `SHA256_get_state`/`SHA256_Init_from_state` exist but live in an internal header and are not in the bindings | yes, tested |
| openssl-sys 0.9.118 `SHA256_CTX` fields | only through `SHA256_Init/Update/Final`, deprecated since OpenSSL 3.0 and absent from no-deprecated builds. OpenSSL 3.5.9 has no EVP state export; `EVP_MD_CTX_serialize` exists on OpenSSL master only and its format is declared opaque and not portable across versions | yes, tested |
| OpenSSL 3.5.9 perlasm `sha256_block_data_order` (`crypto/sha/asm/sha512-x86_64.pl`) | the caller owns the words; the block function is an internal symbol, so it is built from the perlasm source rather than linked from libcrypto | yes, tested |
| dot-asm/cryptogams 4acc4a3 `sha256_block_data_order` (`x86_64/sha512-x86_64.pl`) | same routine from the author's own repository, same calling convention | yes, tested |
| ring 0.17.14 `digest::Context` | no: private fields, `Clone` only | not possible |

What the tests prove (`tests/state.rs` 77 tests, `tests/oneshot.rs` 9, `tests/paths.rs` 1, `tests/test_stock_interchange.py` 184 tests against pirateface 0.3.0 and resumablesha256 1.0), for each of the seven exporting candidates:

- export mid-stream, restore, finish equals the one-shot digest;
- the 40 state bytes are identical to stock's at 64, 16384, 262144, 1048576 and 1048640 bytes;
- a candidate finishes from a stock state and stock finishes from a candidate state with the same digest, and the state can alternate between the two at every 256 KiB boundary;
- beyond 4 GiB against real stock: after 5 GiB the state bytes equal stock's, the digest equals stock's and `hashlib`'s, and resuming works in both directions (takes about two minutes);
- checkpointing off a block boundary, restoring at another offset and restoring at an unaligned offset are refused with stock's error texts;
- the raw pointer update equals the slice update;
- every forced code path of both generated assembly routines produces the reference digests.

`tests/fixtures/stock_checkpoint.txt` was produced by stock and the Python test asserts stock still produces it.

### What the production interface in #3 has to keep

- **Restore takes the expected offset.** `restore(state, expected_offset)` must reject a state whose bit count is not `expected_offset * 8`, and an unaligned offset, as stock does. The spike does this in `decode_checkpoint` (`src/lib.rs`) and `Hasher.restore` (`src/python.rs`) with stock's error texts, and the tests compare both sides on wrong offsets.
- **No Rust reference over a Python buffer while the GIL is released.** Another thread can overwrite a `bytearray` while it is being hashed, and a `&[u8]` over memory that changes is undefined behaviour in Rust. PyO3 0.30.1 deprecates `PyBuffer::as_slice` as unsound for this reason and offers `as_slice_ptr`. The first version of this spike formed such a slice; the reviewer confirmed the digest silently reflects a concurrent overwrite. The spike now carries pointer and length (`update_raw`) from the buffer export down to the block function: the assembly, aws-lc and OpenSSL routes never form a reference, and the sub-block tail is copied with `ptr::copy_nonoverlapping`. Production must do the same. The two sha2 routes cannot: `compress256` and `Digest::update` take slices, so a sha2 fallback has to copy from a mutable exporter or accept only immutable `bytes`. Holding the export still keeps a `bytearray` from being resized or freed; a writer racing the hash gets an unspecified digest, as with `hashlib`.
- **State lives in Rust**, eight words plus a byte count plus at most one pending block, so the checkpoint encoding does not depend on any library's context layout.

### What each candidate uses on other CPUs (from source, not measured here)

| candidate | x86_64 with SHA-NI | x86_64 without | aarch64 with SHA2 extension | selection |
|---|---|---|---|---|
| sha2 0.11.3, sha1 0.11.0 | `x86-sha` intrinsics | portable Rust | `aarch64-sha2` intrinsics | runtime, `cpufeatures`; can be forced with `--cfg sha2_256_backend` |
| ring 0.17.14 | `sha256_block_data_order_hw` | AVX on Intel, else SSSE3, else C | `sha256_block_data_order_hw` | runtime |
| aws-lc-sys 0.48.0 | `sha256_block_data_order_hw` | AVX on Intel, else SSSE3, else C; no AVX2 path for SHA-256 | `sha256_hw` when `CRYPTO_is_ARMv8_SHA256_capable` | runtime |
| OpenSSL 3.5.9 perlasm, dot-asm/cryptogams | `shaext` path | AVX2+BMI1+BMI2, else AVX on Intel, else SSSE3, else scalar | `sha512-armv8.pl` checks `ARMV8_SHA256`, else NEON (OpenSSL; not built here) | runtime, through `OPENSSL_ia32cap_P` / `OPENSSL_armcap_P`, which the embedding code has to fill |

There is no legitimate way to measure SHA-NI speed on this box. `reproduce.sh` runs all three Rust test binaries under `qemu-x86_64 -cpu max`, where runtime detection reports `sha true`, which shows the SHA-NI paths of every candidate keep the state encoding (87 tests pass). Emulation says nothing about speed.

### Licences and required attribution, per route

Each statement was checked against the pinned sources: OpenSSL 3.5.9 from nixpkgs, dot-asm/cryptogams at commit 4acc4a308eab6049d1cf1c7ba61b353a36ce0e2d, and the crates.io metadata.

| route | what is shipped | licence found | attribution a wheel needs | SHA-256 stream | SHA-1 pieces |
|---|---|---|---|---|---|
| A. OpenSSL perlasm | output of `sha512-x86_64.pl` and `sha1-x86_64.pl` through `x86_64-xlate.pl` | Apache-2.0. `sha512-x86_64.pl`: "Licensed under the Apache License 2.0", rights "granted according to the License", no other grant. `sha1-x86_64.pl`: same Apache header plus "dual licensed under OpenSSL and CRYPTOGAMS licenses depending on where you obtain it", so Apache-2.0 when taken from OpenSSL. The 3.5.9 tree has `LICENSE.txt` and no `NOTICE` file | Apache-2.0 section 4: ship the licence text (4a); mark the files as changed (4b), which applies because the symbols are renamed and the output is generated; keep the copyright and attribution notices (4c). The generated `.S` starts at `.text` with no header at all, so the "Copyright 2005-2026 The OpenSSL Project Authors" line, the licence reference and a "generated from OpenSSL 3.5.9, modified" notice have to be added by us. Wheel licence expression `MIT AND Apache-2.0` | 518 | 1036 |
| B. dot-asm/cryptogams | output of `x86_64/sha512-x86_64.pl` | repository `LICENSE`: "Copyright (c) 2006, CRYPTOGAMS by <appro@openssl.org>", three-clause BSD wording, or GPL as the alternative. The script header names the author and carries no licence line of its own; GitHub reports no SPDX id | source keeps the copyright notice, conditions and disclaimer; binary distributions reproduce them in accompanying material; no endorsement use of the name. So ship the CRYPTOGAMS licence text in the sdist and the wheel and put it in a header on the generated file. Wheel licence expression `MIT AND BSD-3-Clause` | 522 | 657: its `sha1-x86_64.pl` is 241 lines with one scalar path and no capability check |
| C. aws-lc-sys | the crate, statically linked | `ISC AND (Apache-2.0 OR ISC) AND Apache-2.0 AND MIT AND BSD-3-Clause AND (Apache-2.0 OR ISC OR MIT) AND (Apache-2.0 OR ISC OR MIT-0)` (crates.io metadata for 0.48.0) | ship the crate's `LICENSE` file; the wheel licence expression has to carry that whole set | 456 | 975 |
| D. sha2 and sha1 crates | the crates, statically linked | `MIT OR Apache-2.0` | ship the chosen licence text with the RustCrypto copyright notice | 240 (343 with `target-cpu=native`) | 621 |

Fast SHA-1 therefore comes only from route A or route C. Route B alone leaves SHA-1 at scalar speed, about the same as the sha1 crate.

### Wheel builds

| route | Linux x86_64/aarch64, macOS, Windows |
|---|---|
| sha2, sha1 | pure Rust, nothing extra |
| aws-lc-sys | C compiler everywhere; pregenerated bindings for Linux gnu/musl, macOS and Windows MSVC on both architectures; Windows needs NASM or the `prebuilt-nasm` feature; builds here in about 30 s without cmake (checked by rebuilding it with cmake removed from `PATH`) |
| openssl-sys | a wheel cannot rely on system libcrypto, so `vendored`: perl and make everywhere, perl and NASM on Windows, and the API in use is deprecated |
| generated assembly, A or B | a C compiler as assembler plus one pregenerated file per flavour (`elf`, `macosx`, `nasm` or `mingw64`; `linux64`, `ios64`, `win64` for aarch64). The spike generates the x86_64 ELF flavour at build time and nothing else |

### Python boundary

Checked against current PyO3 (0.30.1) and maturin (1.15.0 pinned in nixpkgs, 1.16.0 current) docs through context7 and against the crate source:

- `Python::detach` is the current name for releasing the GIL (`allow_threads` was renamed).
- `PyBuffer::<u8>::get` takes any object with the buffer protocol; `bytes`, `bytearray` and `memoryview` are hashed without copying and strided views are refused. The pointer and length rule above applies. Under `abi3` `PyBuffer` needs Python 3.11 or newer.
- Free-threaded Python: since PyO3 0.28 a module is declared free-thread safe by default. There is no limited API for 3.13t and 3.14t, so those need version-specific wheels next to an `abi3` wheel; maturin documents `abi3t` from Python 3.15. `detach` is still wanted there. Building the spike for 3.13t was tried once and failed while creating the uv environment inside nix-shell, so nothing was measured on a free-threaded build.

### Recommendation (provisional until the quiet rerun)

1. **Shape**: keep the state in Rust (`src/blocks.rs`) and treat the library as a block function only. Every candidate is then interchangeable with stock, and the choice of block function is a packaging and licence decision that can change later without touching checkpoints.
2. **The choice is not hit against miss.** In this run every assembly candidate is at or above 450 MB/s on the reference CPU: aws-lc 456, ring 431 to 461 (no state export), OpenSSL and dot-asm perlasm 518 to 522. The AVX2 path is worth about 12 to 13% over AVX. Only the sha2 crate's portable backend (240, or 343 with `target-cpu=native`) is clearly out on CPUs without SHA-NI.
3. **My pick**: route A, OpenSSL perlasm for both SHA-256 and SHA-1 on x86_64, if `MIT AND Apache-2.0` wheels are acceptable. One source, one attribution, the fastest figures for whole-file hash, leaves and pieces. Elsewhere fall back to the sha2 and sha1 crates, which select SHA-NI and the ARMv8 extension at runtime.
4. **If Apache-2.0 assembly is not wanted**: route B for SHA-256 (same speed, BSD-3-style) with SHA-1 from the sha1 crate at about 620 to 660 MB/s per thread. SHA-1 runs on the worker pool, so this costs CPU, not the per-file ceiling: summing the measured per-thread costs (whole-file 518, leaves 494, SHA-1 1036 or 657) gives roughly 405 against 365 MB/s on two cores and no difference once four cores are available. That sum is arithmetic on the tables, not a measurement.
5. **If no vendored assembly is wanted**: route C, `aws-lc-sys` through `SHA256_TransformBlocks` and `SHA1`. Supported API, fast SHA-1, about 12% slower SHA-256 without SHA-NI, a heavier build and the longest licence expression.
6. **Language**: nothing measured argues against Rust. All hot loops are assembly either way, the PyO3 boundary costs nothing beyond noise, and two threads take 1.02x to 1.07x the time of one against 2.01x for stock.

Open points: the whole-file hash is one serial stream, so about 520 MB/s is the per-file ceiling on this CPU whatever the rest of the pipeline does. Which licence route is acceptable is the owner's decision.
