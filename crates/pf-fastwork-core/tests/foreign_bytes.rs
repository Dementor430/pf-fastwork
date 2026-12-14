use pf_fastwork_core::ForeignBytes;

#[test]
fn slice_is_viewed_in_place() {
    let bytes = [1u8, 2, 3, 4, 5];
    let foreign = ForeignBytes::from_slice(&bytes);
    assert_eq!(foreign.as_ptr(), bytes.as_ptr());
    assert_eq!(foreign.len(), 5);
    assert!(!foreign.is_empty());
}

#[test]
fn split_keeps_every_byte_in_order() {
    let bytes = [1u8, 2, 3, 4, 5];
    for middle in 0..=bytes.len() {
        let (head, tail) = ForeignBytes::from_slice(&bytes).split_at(middle);
        let mut copy = [0u8; 5];
        head.copy_to(&mut copy[..middle]);
        tail.copy_to(&mut copy[middle..]);
        assert_eq!(copy, bytes);
        assert_eq!((head.len(), tail.len()), (middle, 5 - middle));
    }
}

#[test]
#[should_panic]
fn split_beyond_the_end_is_refused() {
    let bytes = [1u8, 2, 3];
    let _ = ForeignBytes::from_slice(&bytes).split_at(4);
}

#[test]
#[should_panic]
fn copy_into_a_target_of_another_size_is_refused() {
    let bytes = [1u8, 2, 3];
    ForeignBytes::from_slice(&bytes).copy_to(&mut [0u8; 2]);
}

#[test]
fn empty_bytes_without_an_address_split_and_copy() {
    let nothing = unsafe { ForeignBytes::readable_for(std::ptr::null(), 0) };
    let (head, tail) = nothing.split_at(0);
    assert!(head.is_empty() && tail.is_empty());
    nothing.copy_to(&mut []);
}
