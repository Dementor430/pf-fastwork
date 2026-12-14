import dataclasses
import hashlib

from pirateface.seed import hybrid
from pirateface.work import source

BLOCK = hybrid.BLOCK
SMALLEST_PIECE = 1 << hybrid.MIN_EXP
PIECE_LENGTHS = [1 << exponent for exponent in range(hybrid.MIN_EXP, hybrid.MAX_EXP + 3)]
DEFAULT_SPAN = source.SPAN


@dataclasses.dataclass(frozen=True)
class Case:
    name: str
    sizes: dict
    piece_length: int = SMALLEST_PIECE
    span: int = DEFAULT_SPAN
    redirect_to_cdn: bool = False

    @property
    def total_size(self):
        return sum(self.sizes.values())

    def contents(self):
        return {path: payload(f"{self.name}/{path}", size) for path, size in self.sizes.items()}


def payload(label, size):
    return hashlib.shake_256(label.encode()).digest(size)


def _single(name, size):
    return Case(name, {"model.bin": size})


P = SMALLEST_PIECE
MIXED = {"big.bin": 5242999, "empty.bin": 0, "exact.bin": P, "sub/mid.bin": 3 * BLOCK, "tiny.txt": 100}
SPANNED = {"long.bin": 5 * P + 123, "short.bin": P // 2}

SINGLE_FILE_CASES = [
    _single("single-empty", 0),
    _single("single-one-byte", 1),
    _single("single-under-one-block", 100),
    _single("single-exactly-one-block", BLOCK),
    _single("single-one-byte-over-a-block", BLOCK + 1),
    _single("single-one-byte-under-a-piece", P - 1),
    _single("single-exactly-one-piece", P),
    _single("single-one-byte-over-a-piece", P + 1),
    _single("single-whole-pieces", 4 * P),
    _single("single-not-block-aligned", 3 * P + 2 * BLOCK + 7),
    _single("single-odd-piece-count-block-aligned", 5 * P + BLOCK),
]

MULTI_FILE_CASES = [
    Case("multi-mixed", MIXED),
    Case("multi-mixed-through-cdn-redirect", MIXED, redirect_to_cdn=True),
    Case(
        "multi-every-boundary",
        {
            "a-under-piece.bin": P - 1,
            "b-exact-piece.bin": P,
            "c-over-piece.bin": P + 1,
            "d-exact-block.bin": BLOCK,
            "e-over-block.bin": BLOCK + 1,
            "f-two-pieces.bin": 2 * P,
            "g-one-byte.bin": 1,
            "h-unaligned.bin": 2 * P + BLOCK + 7,
        },
    ),
    Case("multi-equal-pads", {"first.bin": 100, "second.bin": 100, "third.bin": 100}),
    Case("multi-all-empty", {"a.bin": 0, "b.bin": 0}),
    Case("multi-empty-first-and-last", {"a.bin": 0, "m.bin": P + 5, "z.bin": 0}),
    Case("multi-last-file-ends-on-piece", {"a.bin": 77, "z.bin": 2 * P}),
    Case(
        "multi-nested-paths-in-shuffled-job-order",
        {
            "z.bin": 10,
            "b/a.c": 20,
            "b/a/c": 30,
            "a.b": 40,
            "a-b/c": 50,
            "a/b": 60,
            "a/B": 70,
            "Z/z": 80,
            "aa": 90,
            "été/modèle.bin": BLOCK + 3,
            "with space/we ights.bin": P + 1,
            "deep/er/and/deeper/file.bin": 2 * BLOCK,
            "deep/er/and/deep.bin": 5,
            "A": 0,
        },
    ),
]

SPAN_CASES = [
    Case(f"span-{label}", SPANNED, span=span)
    for label, span in [
        ("one-byte", 1),
        ("one-block", BLOCK),
        ("half-a-piece", P // 2),
        ("exactly-a-piece", P),
        ("two-pieces", 2 * P),
        ("larger-than-the-file", 8 * P),
    ]
]

SPAN_NOT_A_PIECE_MULTIPLE_CASES = [
    Case("span-one-and-a-half-pieces", SPANNED, span=P + P // 2),
    Case("span-a-piece-and-a-block", SPANNED, span=P + BLOCK),
    Case("span-a-piece-and-a-byte", SPANNED, span=P + 1),
]

PIECE_LENGTH_CASES = [
    Case(f"piece-length-{length >> 10}-kib", {"model.bin": length + BLOCK + 1, "tiny.txt": 100}, piece_length=length)
    for length in PIECE_LENGTHS
]

CASES = SINGLE_FILE_CASES + MULTI_FILE_CASES + SPAN_CASES + SPAN_NOT_A_PIECE_MULTIPLE_CASES + PIECE_LENGTH_CASES
