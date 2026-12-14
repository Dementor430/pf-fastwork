use pf_fastwork_core::{
    HashBackend, StateError, available_backends, backend_named, preferred_backend,
};
use pyo3::buffer::PyUntypedBuffer;
use pyo3::exceptions::{PyBufferError, PyValueError};
use pyo3::prelude::*;
use pyo3::pybacked::PyBackedBytes;
use pyo3::types::{PyBytes, PyInt, PyType};

const BLOCK_BYTES: u64 = pf_fastwork_core::SHA256_BLOCK_BYTES as u64;

struct ExportedBytes {
    start: *const u8,
    length: usize,
}

unsafe impl Send for ExportedBytes {}

fn state_error(error: StateError) -> PyErr {
    PyValueError::new_err(error.to_string())
}

fn chosen_backend(name: Option<&str>) -> PyResult<&'static HashBackend> {
    match name {
        None => Ok(preferred_backend()),
        Some(name) => backend_named(name)
            .ok_or_else(|| PyValueError::new_err(format!("unknown SHA-256 backend '{name}'"))),
    }
}

fn expected_byte_count(expected_bytes: &Bound<'_, PyInt>) -> PyResult<u64> {
    if expected_bytes.lt(0)? || !expected_bytes.rem(BLOCK_BYTES)?.eq(0)? {
        return Err(state_error(StateError::InvalidState));
    }
    expected_bytes
        .extract()
        .map_err(|_| state_error(StateError::OffsetMismatch))
}

#[pyclass(module = "pf_fastwork._native")]
struct ResumableSha256 {
    hasher: pf_fastwork_core::ResumableSha256,
    backend: &'static str,
}

#[pymethods]
impl ResumableSha256 {
    #[new]
    #[pyo3(signature = (backend=None))]
    fn new(backend: Option<&str>) -> PyResult<Self> {
        let backend = chosen_backend(backend)?;
        Ok(Self {
            hasher: pf_fastwork_core::ResumableSha256::new(backend.sha256_compression),
            backend: backend.name,
        })
    }

    #[classmethod]
    #[pyo3(signature = (state, expected_bytes, backend=None))]
    fn restore(
        _class: &Bound<'_, PyType>,
        state: PyBackedBytes,
        expected_bytes: &Bound<'_, PyInt>,
        backend: Option<&str>,
    ) -> PyResult<Self> {
        let backend = chosen_backend(backend)?;
        if state.len() != pf_fastwork_core::STATE_BYTES {
            return Err(state_error(StateError::InvalidState));
        }
        let hasher = pf_fastwork_core::ResumableSha256::restore(
            backend.sha256_compression,
            &state,
            expected_byte_count(expected_bytes)?,
        )
        .map_err(state_error)?;
        Ok(Self {
            hasher,
            backend: backend.name,
        })
    }

    fn update(&mut self, py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<()> {
        let buffer = PyUntypedBuffer::get(data)?;
        if !buffer.is_c_contiguous() {
            return Err(PyBufferError::new_err("update needs a contiguous buffer"));
        }
        let exported = ExportedBytes {
            start: buffer.buf_ptr().cast::<u8>(),
            length: buffer.len_bytes(),
        };
        let hasher = &mut self.hasher;
        py.detach(move || {
            let exported = exported;
            unsafe { hasher.update_raw(exported.start, exported.length) }
        });
        Ok(())
    }

    fn state<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyBytes>> {
        let state = self.hasher.state().map_err(state_error)?;
        Ok(PyBytes::new(py, &state))
    }

    fn digest<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.hasher.digest())
    }

    fn hexdigest(&self) -> String {
        self.hasher
            .digest()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    }

    #[getter]
    fn backend(&self) -> &'static str {
        self.backend
    }
}

#[pyfunction]
fn sha256_backend() -> &'static str {
    preferred_backend().name
}

#[pyfunction]
fn sha256_backends() -> Vec<&'static str> {
    available_backends()
        .iter()
        .map(|backend| backend.name)
        .collect()
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<ResumableSha256>()?;
    module.add_function(wrap_pyfunction!(sha256_backend, module)?)?;
    module.add_function(wrap_pyfunction!(sha256_backends, module)?)?;
    Ok(())
}
