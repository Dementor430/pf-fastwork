use crate::ports::{Sha256Digest, Sha256OneShot};

pub const LEAF_BYTES: usize = 16 * 1024;
pub const ZERO_HASH: Sha256Digest = [0; 32];

const HASH_BYTES: usize = 32;

pub fn merkle_root(
    leaves: &[Sha256Digest],
    pad: Sha256Digest,
    sha256: &dyn Sha256OneShot,
) -> Sha256Digest {
    let width = leaves.len().max(1).next_power_of_two();
    let mut layer = leaves.to_vec();
    layer.resize(width, pad);
    while layer.len() > 1 {
        layer = layer
            .as_chunks::<2>()
            .0
            .iter()
            .map(|[left, right]| {
                let mut pair = [0u8; 2 * HASH_BYTES];
                pair[..HASH_BYTES].copy_from_slice(left);
                pair[HASH_BYTES..].copy_from_slice(right);
                sha256.digest(&pair)
            })
            .collect();
    }
    layer[0]
}
