mod file_hasher;

use pf_fastwork_core::{
    ForeignBytes, HashBackend, StateError, available_backends, backend_named, preferred_backend,
};
use pyo3::exceptions::PyValueError;
use pyo3::ffi;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyInt, PyType};

const BLOCK_BYTES: u64 = pf_fastwork_core::SHA256_BLOCK_BYTES as u64;

struct ContiguousExport {
    view: Box<ffi::Py_buffer>,
}

impl ContiguousExport {
    fn of(exporter: &Bound<'_, PyAny>) -> PyResult<Self> {
        let mut view = Box::new(ffi::Py_buffer::new());
        let refused =
            unsafe { ffi::PyObject_GetBuffer(exporter.as_ptr(), &mut *view, ffi::PyBUF_SIMPLE) };
        if refused != 0 {
            return Err(PyErr::fetch(exporter.py()));
        }
        Ok(Self { view })
    }

    fn bytes(&self) -> ForeignBytes<'_> {
        unsafe { ForeignBytes::readable_for(self.view.buf.cast::<u8>(), self.view.len as usize) }
    }
}

impl Drop for ContiguousExport {
    fn drop(&mut self) {
        Python::attach(|_| unsafe { ffi::PyBuffer_Release(&mut *self.view) });
    }
}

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
        state: &Bound<'_, PyAny>,
        expected_bytes: &Bound<'_, PyInt>,
        backend: Option<&str>,
    ) -> PyResult<Self> {
        let backend = chosen_backend(backend)?;
        let exported = ContiguousExport::of(state)?;
        if exported.bytes().len() != pf_fastwork_core::STATE_BYTES {
            return Err(state_error(StateError::InvalidState));
        }
        let mut state = [0u8; pf_fastwork_core::STATE_BYTES];
        exported.bytes().copy_to(&mut state);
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
        let exported = ContiguousExport::of(data)?;
        let bytes = exported.bytes();
        let hasher = &mut self.hasher;
        py.detach(move || hasher.update_foreign(bytes));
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

#[pymodule(gil_used = true)]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<ResumableSha256>()?;
    module.add_function(wrap_pyfunction!(sha256_backend, module)?)?;
    module.add_function(wrap_pyfunction!(sha256_backends, module)?)?;
    file_hasher::register(module)?;
    Ok(())
}
