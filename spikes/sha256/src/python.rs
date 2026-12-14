use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyBufferError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::{
    AwsLcBlocks, AwsLcContext, Checkpoint, CryptogamsBlocks, DotAsmBlocks, OpenSslContext,
    ResumableSha256, Sha2Compress, Sha2Serialized, StateError,
};

const IMPLEMENTATIONS: [&str; 7] = [
    "sha2-compress",
    "sha2-serialize",
    "aws-lc-context",
    "aws-lc-blocks",
    "openssl-context",
    "openssl-perlasm-blocks",
    "dot-asm-blocks",
];

trait Candidate: Send + Sync {
    unsafe fn update_raw(&mut self, data: *const u8, length: usize);
    fn checkpoint(&self) -> Result<Checkpoint, StateError>;
    fn digest(&self) -> [u8; 32];
}

impl<H: ResumableSha256> Candidate for H {
    unsafe fn update_raw(&mut self, data: *const u8, length: usize) {
        unsafe {
            ResumableSha256::update_raw(self, data, length);
        }
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        ResumableSha256::checkpoint(self)
    }

    fn digest(&self) -> [u8; 32] {
        self.clone().finalize()
    }
}

struct ExportedBytes {
    start: *const u8,
    length: usize,
}

unsafe impl Send for ExportedBytes {}

fn state_error(error: StateError) -> PyErr {
    PyValueError::new_err(match error {
        StateError::NotAtBlockBoundary => "SHA-256 checkpoint requires a 64-byte boundary",
        StateError::InvalidBitCount => "invalid SHA-256 checkpoint",
        StateError::OffsetMismatch => "SHA-256 checkpoint length does not match source offset",
    })
}

type Resume<'a> = Option<(&'a Checkpoint, u64)>;

fn open<H: ResumableSha256>(resume: Resume) -> Result<Box<dyn Candidate>, StateError> {
    Ok(Box::new(match resume {
        Some((checkpoint, expected_bytes)) => H::restore(checkpoint, expected_bytes)?,
        None => H::new(),
    }))
}

fn open_named(implementation: &str, resume: Resume) -> PyResult<Hasher> {
    let candidate = match implementation {
        "sha2-compress" => open::<Sha2Compress>(resume),
        "sha2-serialize" => open::<Sha2Serialized>(resume),
        "aws-lc-context" => open::<AwsLcContext>(resume),
        "aws-lc-blocks" => open::<AwsLcBlocks>(resume),
        "openssl-context" => open::<OpenSslContext>(resume),
        "openssl-perlasm-blocks" => open::<CryptogamsBlocks>(resume),
        "dot-asm-blocks" => open::<DotAsmBlocks>(resume),
        unknown => {
            return Err(PyValueError::new_err(format!(
                "unknown implementation {unknown}"
            )));
        }
    };
    Ok(Hasher {
        candidate: candidate.map_err(state_error)?,
    })
}

#[pyclass]
struct Hasher {
    candidate: Box<dyn Candidate>,
}

#[pymethods]
impl Hasher {
    #[new]
    fn new(implementation: &str) -> PyResult<Self> {
        open_named(implementation, None)
    }

    #[staticmethod]
    fn restore(implementation: &str, state: &[u8], expected_size: u64) -> PyResult<Self> {
        let checkpoint: Checkpoint = state
            .try_into()
            .map_err(|_| PyValueError::new_err("invalid SHA-256 checkpoint"))?;
        open_named(implementation, Some((&checkpoint, expected_size)))
    }

    fn update(&mut self, py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<()> {
        let buffer = PyBuffer::<u8>::get(data)?;
        if !buffer.is_c_contiguous() {
            return Err(PyBufferError::new_err("update needs a contiguous buffer"));
        }
        let exported = ExportedBytes {
            start: buffer.buf_ptr().cast::<u8>(),
            length: buffer.len_bytes(),
        };
        let candidate = &mut self.candidate;
        py.detach(move || {
            let exported = exported;
            unsafe { candidate.update_raw(exported.start, exported.length) }
        });
        Ok(())
    }

    fn checkpoint<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let checkpoint = self.candidate.checkpoint().map_err(state_error)?;
        Ok(PyBytes::new(py, &checkpoint))
    }

    fn hexdigest(&self) -> String {
        self.candidate
            .digest()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    }
}

#[pyfunction]
fn implementations() -> Vec<&'static str> {
    IMPLEMENTATIONS.to_vec()
}

#[pymodule]
fn sha256_spike(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Hasher>()?;
    module.add_function(wrap_pyfunction!(implementations, module)?)?;
    Ok(())
}
