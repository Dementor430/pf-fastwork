mod support;

use pf_fastwork_core::{ZERO_HASH, available_backends, merkle_root};
use sha2::{Digest, Sha256};
use support::pipeline::reference_merkle_root;
use support::{hex, unhex};

const STOCK: &str = include_str!("fixtures/stock_file_hashes.txt");

fn fixture_leaf(index: u32) -> [u8; 32] {
    Sha256::digest(index.to_be_bytes()).into()
}

#[test]
fn roots_equal_the_roots_stock_computes() {
    let mut checked = 0;
    for line in STOCK.lines().filter(|line| line.starts_with("merkle ")) {
        let fields: Vec<&str> = line.split(' ').collect();
        let count: u32 = fields[1].parse().unwrap();
        let pad: [u8; 32] = unhex(fields[2]).try_into().unwrap();
        let leaves: Vec<[u8; 32]> = (0..count).map(fixture_leaf).collect();
        for backend in available_backends() {
            assert_eq!(
                hex(&merkle_root(&leaves, pad, backend.sha256)),
                fields[3],
                "{count} leaves, {}",
                backend.name
            );
        }
        checked += 1;
    }
    assert_eq!(checked, 24);
}

#[test]
fn no_leaves_give_the_pad_and_one_leaf_is_its_own_root() {
    let sha256 = available_backends()[0].sha256;
    let pad = fixture_leaf(7);
    assert_eq!(merkle_root(&[], pad, sha256), pad);
    assert_eq!(
        merkle_root(&[fixture_leaf(1)], pad, sha256),
        fixture_leaf(1)
    );
}

#[test]
fn roots_equal_a_straightforward_reference_for_every_count_up_to_a_piece_and_beyond() {
    let sha256 = available_backends()[0].sha256;
    let leaves: Vec<[u8; 32]> = (0..70).map(fixture_leaf).collect();
    for count in 0..=leaves.len() {
        assert_eq!(
            merkle_root(&leaves[..count], ZERO_HASH, sha256),
            reference_merkle_root(&leaves[..count], ZERO_HASH),
            "{count} leaves"
        );
    }
}
