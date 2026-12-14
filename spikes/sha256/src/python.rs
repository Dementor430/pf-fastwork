use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyBufferError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::{
    AwsLcBlocks, AwsLcContext, Checkpoint, CryptogamsBlocks, OpenSslContext, ResumableSha256,
    Sha2Compress, Sha2Serialized, StateError,
};

const IMPLEMENTATIONS: [&str; 6] =
    ["sha2-compress", "sha2-serialize", "aws-lc-context", "aws-lc-blocks", "openssl-context", "cryptogams-blocks"];

trait Candidate: Send + Sync {
    fn update(&mut self, data: &[u8]);
    fn checkpoint(&self) -> Result<Checkpoint, StateError>;
    fn digest(&self) -> [u8; 32];
}

impl<H: ResumableSha256> Candidate for H {
    fn update(&mut self, data: &[u8]) {
        ResumableSha256::update(self, data);
    }

    fn checkpoint(&self) -> Result<Checkpoint, StateError> {
        ResumableSha256::checkpoint(self)
    }

    fn digest(&self) -> [u8; 32] {
        self.clone().finalize()
    }
}

fn state_error(error: StateError) -> PyErr {
    PyValueError::new_err(match error {
        StateError::NotAtBlockBoundary => "SHA-256 checkpoint requires a 64-byte boundary",
        StateError::InvalidBitCount => "invalid SHA-256 checkpoint",
    })
}

fn open<H: ResumableSha256>(state: Option<&Checkpoint>) -> Result<Box<dyn Candidate>, StateError> {
    Ok(Box::new(match state {
        Some(checkpoint) => H::restore(checkpoint)?,
        None => H::new(),
    }))
}

#[pyclass]
struct Hasher {
    candidate: Box<dyn Candidate>,
}

#[pymethods]
impl Hasher {
    #[new]
    #[pyo3(signature = (implementation, state=None))]
    fn new(implementation: &str, state: Option<&[u8]>) -> PyResult<Self> {
        let checkpoint: Option<Checkpoint> = state
            .map(|bytes| bytes.try_into().map_err(|_| PyValueError::new_err("invalid SHA-256 checkpoint")))
            .transpose()?;
        let state = checkpoint.as_ref();
        let candidate = match implementation {
            "sha2-compress" => open::<Sha2Compress>(state),
            "sha2-serialize" => open::<Sha2Serialized>(state),
            "aws-lc-context" => open::<AwsLcContext>(state),
            "aws-lc-blocks" => open::<AwsLcBlocks>(state),
            "openssl-context" => open::<OpenSslContext>(state),
            "cryptogams-blocks" => open::<CryptogamsBlocks>(state),
            unknown => return Err(PyValueError::new_err(format!("unknown implementation {unknown}"))),
        };
        Ok(Self { candidate: candidate.map_err(state_error)? })
    }

    fn update(&mut self, py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<()> {
        let buffer = PyBuffer::<u8>::get(data)?;
        if !buffer.is_c_contiguous() {
            return Err(PyBufferError::new_err("update needs a contiguous buffer"));
        }
        let bytes = unsafe { std::slice::from_raw_parts(buffer.buf_ptr().cast::<u8>(), buffer.len_bytes()) };
        let candidate = &mut self.candidate;
        py.detach(|| candidate.update(bytes));
        Ok(())
    }

    fn checkpoint<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let checkpoint = self.candidate.checkpoint().map_err(state_error)?;
        Ok(PyBytes::new(py, &checkpoint))
    }

    fn hexdigest(&self) -> String {
        self.candidate.digest().iter().map(|byte| format!("{byte:02x}")).collect()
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
