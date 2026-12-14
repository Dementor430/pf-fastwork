use std::marker::PhantomData;
use std::ptr;

#[derive(Clone, Copy)]
pub struct ForeignBytes<'owner> {
    start: *const u8,
    length: usize,
    owner: PhantomData<&'owner ()>,
}

unsafe impl Send for ForeignBytes<'_> {}

impl<'owner> ForeignBytes<'owner> {
    #[allow(clippy::missing_safety_doc)]
    pub unsafe fn readable_for(start: *const u8, length: usize) -> Self {
        Self {
            start,
            length,
            owner: PhantomData,
        }
    }

    pub fn from_slice(bytes: &'owner [u8]) -> Self {
        unsafe { Self::readable_for(bytes.as_ptr(), bytes.len()) }
    }

    pub fn as_ptr(&self) -> *const u8 {
        self.start
    }

    pub fn len(&self) -> usize {
        self.length
    }

    pub fn is_empty(&self) -> bool {
        self.length == 0
    }

    pub fn split_at(self, middle: usize) -> (Self, Self) {
        assert!(middle <= self.length);
        unsafe {
            (
                Self::readable_for(self.start, middle),
                Self::readable_for(self.start.wrapping_add(middle), self.length - middle),
            )
        }
    }

    pub fn copy_to(&self, target: &mut [u8]) {
        assert_eq!(target.len(), self.length);
        if self.length > 0 {
            unsafe { ptr::copy_nonoverlapping(self.start, target.as_mut_ptr(), self.length) }
        }
    }
}
