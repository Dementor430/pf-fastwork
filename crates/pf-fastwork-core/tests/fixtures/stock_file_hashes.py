import hashlib
import io
import sys
import threading

from pirateface.seed import hybrid

CASES = [
    (0, 262144, True),
    (1, 262144, True),
    (1, 262144, False),
    (16384, 262144, True),
    (16385, 262144, False),
    (262143, 262144, True),
    (262144, 262144, True),
    (262145, 262144, True),
    (262145, 262144, False),
    (835591, 262144, True),
    (835591, 262144, False),
    (1048576, 262144, True),
    (1327104, 262144, False),
    (1310843, 524288, True),
    (2113544, 1048576, True),
    (49159, 32768, True),
]
MERKLE_LEAF_COUNTS = [0, 1, 2, 3, 4, 5, 7, 8, 9, 16, 17, 31]


def patterned_message(length):
    return bytes((i * 7 + 3) % 251 for i in range(length))


def merkle_leaf(index):
    return hashlib.sha256(index.to_bytes(4, "big")).digest()


def file_line(size, piece_length, padded):
    per_piece = hybrid.blocks_per_piece(piece_length)
    piece_pad = hybrid._merkle([hybrid.ZERO] * per_piece, hybrid.ZERO)
    data = patterned_message(size)
    captured = {}
    real_file_v2 = hybrid._file_v2

    def capturing_file_v2(size, leaves, piece_roots, *rest):
        captured["tail"], captured["roots"] = b"".join(leaves), b"".join(piece_roots)
        return real_file_v2(size, leaves, piece_roots, *rest)

    hybrid._file_v2 = capturing_file_v2
    try:
        _, _, _, v1, sha256, block_file = hybrid._hash_file_parallel(
            lambda: io.BytesIO(data),
            per_piece=per_piece,
            plen=piece_length,
            piece_pad=piece_pad,
            padded=padded,
            keep_sums=True,
            keep_blocks=True,
            stop=threading.Event(),
        )
    finally:
        hybrid._file_v2 = real_file_v2
    with block_file:
        block_file.seek(0)
        leaves = hashlib.sha256(block_file.read()).hexdigest()
    fields = [size, piece_length, int(padded), v1.hex(), captured["roots"].hex(), captured["tail"].hex(), leaves, sha256]
    return " ".join(str(field) if field != "" else "-" for field in fields)


def merkle_line(count, pad):
    leaves = [merkle_leaf(index) for index in range(count)]
    return f"{count} {pad.hex()} {hybrid._merkle(leaves, pad).hex()}"


def render():
    lines = [f"file {file_line(*case)}" for case in CASES]
    lines += [f"merkle {merkle_line(count, hybrid.ZERO)}" for count in MERKLE_LEAF_COUNTS]
    lines += [f"merkle {merkle_line(count, merkle_leaf(999))}" for count in MERKLE_LEAF_COUNTS]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
