use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use pf_fastwork_core::adapters::thread_pool::ThreadPool;
use pf_fastwork_core::{
    ForeignBytes, HashBackend, HashPorts, HashingError, Layout, Resume, SpanBytes,
};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyType};

use super::{ContiguousExport, chosen_backend};

const DEFAULT_WINDOW: usize = 4;
const MOST_DEFAULT_WORKERS: usize = 4;
const THREAD_NAME_PREFIX: &str = "pf-hash";
const PATIENCE_BETWEEN_SIGNAL_CHECKS: Duration = Duration::from_millis(50);

fn hashing_error(error: HashingError) -> PyErr {
    match error {
        HashingError::PieceLength
        | HashingError::ResumeOffset
        | HashingError::ResumeHashes
        | HashingError::ResumeState(_) => PyValueError::new_err(error.to_string()),
        _ => PyRuntimeError::new_err(error.to_string()),
    }
}

fn default_workers() -> usize {
    std::thread::available_parallelism()
        .map_or(1, usize::from)
        .min(MOST_DEFAULT_WORKERS)
}

#[pyclass(module = "pf_fastwork._native", frozen)]
pub struct HashingPool {
    pool: Arc<ThreadPool>,
    backend: &'static HashBackend,
}

#[pymethods]
impl HashingPool {
    #[new]
    #[pyo3(signature = (workers=None, *, backend=None))]
    fn new(workers: Option<usize>, backend: Option<&str>) -> PyResult<Self> {
        let backend = chosen_backend(backend)?;
        let pool = ThreadPool::start(workers.unwrap_or_else(default_workers), THREAD_NAME_PREFIX)
            .map_err(|error| PyValueError::new_err(error.to_string()))?;
        Ok(Self {
            pool: Arc::new(pool),
            backend,
        })
    }

    #[getter]
    fn workers(&self) -> usize {
        self.pool.workers()
    }

    #[getter]
    fn backend(&self) -> &'static str {
        self.backend.name
    }

    fn close(&self, py: Python<'_>) {
        let pool = &self.pool;
        py.detach(|| pool.close());
    }

    fn __enter__(slf: Py<Self>) -> Py<Self> {
        slf
    }

    #[pyo3(signature = (*_exception))]
    fn __exit__(&self, py: Python<'_>, _exception: &Bound<'_, PyAny>) {
        self.close(py);
    }
}

struct Retired {
    export: ContiguousExport,
    on_release: Option<Py<PyAny>>,
    accepted: Arc<AtomicBool>,
}

unsafe impl Send for Retired {}

type RetiredSpans = Arc<Mutex<Vec<Retired>>>;

fn retired(spans: &RetiredSpans) -> MutexGuard<'_, Vec<Retired>> {
    spans.lock().unwrap_or_else(PoisonError::into_inner)
}

struct ExportedSpan {
    held: Option<Retired>,
    retired: RetiredSpans,
}

unsafe impl Sync for ExportedSpan {}

impl SpanBytes for ExportedSpan {
    fn bytes(&self) -> ForeignBytes<'_> {
        self.held.as_ref().unwrap().export.bytes()
    }
}

impl Drop for ExportedSpan {
    fn drop(&mut self) {
        if let Some(held) = self.held.take() {
            retired(&self.retired).push(held);
        }
    }
}

#[pyclass(module = "pf_fastwork._native", frozen, get_all)]
pub struct Committed {
    offset: u64,
    v1: Py<PyBytes>,
    roots: Py<PyBytes>,
    leaves: Py<PyBytes>,
    sha256_state: Py<PyBytes>,
}

#[pyclass(module = "pf_fastwork._native", frozen, get_all)]
pub struct Finished {
    size: u64,
    v1: Py<PyBytes>,
    roots: Py<PyBytes>,
    tail_leaves: Py<PyBytes>,
    leaves: Py<PyBytes>,
    sha256: String,
}

fn copied(buffer: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    let export = ContiguousExport::of(buffer)?;
    let mut copy = vec![0u8; export.bytes().len()];
    export.bytes().copy_to(&mut copy);
    Ok(copy)
}

#[pyclass(module = "pf_fastwork._native")]
pub struct FileHasher {
    hasher: pf_fastwork_core::FileHasher<ExportedSpan>,
    retired: RetiredSpans,
    window: usize,
}

impl FileHasher {
    fn layout(piece_length: u64, pad_last_piece: bool, keep_leaves: bool) -> Layout {
        Layout {
            piece_length,
            pad_last_v1_piece: pad_last_piece,
            keep_leaves,
        }
    }

    fn ports(pool: &HashingPool) -> HashPorts {
        HashPorts {
            sha256_compression: pool.backend.sha256_compression,
            sha256: pool.backend.sha256,
            sha1: pool.backend.sha1_stream,
        }
    }

    fn around(
        hasher: Result<pf_fastwork_core::FileHasher<ExportedSpan>, HashingError>,
        window: Option<usize>,
    ) -> PyResult<Self> {
        let window = window.unwrap_or(DEFAULT_WINDOW);
        if window == 0 {
            return Err(PyValueError::new_err(
                "the window must allow at least one span in flight",
            ));
        }
        Ok(Self {
            hasher: hasher.map_err(hashing_error)?,
            retired: RetiredSpans::default(),
            window,
        })
    }

    fn release_retired_spans(&self, py: Python<'_>) -> PyResult<()> {
        let released = std::mem::take(&mut *retired(&self.retired));
        let mut first_error = None;
        for span in released {
            drop(span.export);
            if let Some(on_release) = span.on_release
                && span.accepted.load(Ordering::Relaxed)
                && let Err(error) = on_release.call0(py)
            {
                first_error.get_or_insert(error);
            }
        }
        first_error.map_or(Ok(()), Err)
    }

    fn wait_until_idle(&self, py: Python<'_>, heed_signals: bool) -> PyResult<()> {
        let hasher = &self.hasher;
        while !py.detach(|| hasher.wait_until_idle(PATIENCE_BETWEEN_SIGNAL_CHECKS)) {
            if heed_signals {
                py.check_signals()?;
            }
        }
        Ok(())
    }
}

#[pymethods]
impl FileHasher {
    #[new]
    #[pyo3(signature = (pool, piece_length, *, pad_last_piece, window=None, keep_leaves=true))]
    fn new(
        pool: &Bound<'_, HashingPool>,
        piece_length: u64,
        pad_last_piece: bool,
        window: Option<usize>,
        keep_leaves: bool,
    ) -> PyResult<Self> {
        let pool = pool.get();
        Self::around(
            pf_fastwork_core::FileHasher::new(
                pool.pool.clone(),
                Self::ports(pool),
                Self::layout(piece_length, pad_last_piece, keep_leaves),
            ),
            window,
        )
    }

    #[classmethod]
    #[pyo3(signature = (pool, piece_length, *, pad_last_piece, offset, sha256_state, v1, roots, window=None, keep_leaves=true))]
    #[allow(clippy::too_many_arguments)]
    fn resume(
        _class: &Bound<'_, PyType>,
        pool: &Bound<'_, HashingPool>,
        piece_length: u64,
        pad_last_piece: bool,
        offset: u64,
        sha256_state: &Bound<'_, PyAny>,
        v1: &Bound<'_, PyAny>,
        roots: &Bound<'_, PyAny>,
        window: Option<usize>,
        keep_leaves: bool,
    ) -> PyResult<Self> {
        let pool = pool.get();
        let (sha256_state, v1, roots) = (copied(sha256_state)?, copied(v1)?, copied(roots)?);
        Self::around(
            pf_fastwork_core::FileHasher::resume(
                pool.pool.clone(),
                Self::ports(pool),
                Self::layout(piece_length, pad_last_piece, keep_leaves),
                Resume {
                    offset,
                    sha256_state: &sha256_state,
                    v1: &v1,
                    roots: &roots,
                },
            ),
            window,
        )
    }

    #[pyo3(signature = (data, on_release=None))]
    fn add(
        &mut self,
        py: Python<'_>,
        data: &Bound<'_, PyAny>,
        on_release: Option<Py<PyAny>>,
    ) -> PyResult<()> {
        let (hasher, window) = (&self.hasher, self.window);
        while !py
            .detach(|| hasher.wait_for_room(window, PATIENCE_BETWEEN_SIGNAL_CHECKS))
            .map_err(hashing_error)?
        {
            py.check_signals()?;
        }
        self.release_retired_spans(py)?;
        self.hasher.check_open().map_err(hashing_error)?;
        let export = ContiguousExport::of(data)?;
        let accepted = Arc::new(AtomicBool::new(true));
        let span = ExportedSpan {
            held: Some(Retired {
                export,
                on_release,
                accepted: accepted.clone(),
            }),
            retired: self.retired.clone(),
        };
        let hasher = &mut self.hasher;
        py.detach(|| hasher.add(span)).map_err(|error| {
            accepted.store(false, Ordering::Relaxed);
            hashing_error(error)
        })
    }

    fn take_committed(&mut self, py: Python<'_>) -> PyResult<Committed> {
        self.release_retired_spans(py)?;
        let committed = self.hasher.take_committed().map_err(hashing_error)?;
        Ok(Committed {
            offset: committed.offset,
            v1: PyBytes::new(py, &committed.v1).unbind(),
            roots: PyBytes::new(py, &committed.roots).unbind(),
            leaves: PyBytes::new(py, &committed.leaves).unbind(),
            sha256_state: PyBytes::new(py, &committed.sha256_state).unbind(),
        })
    }

    fn finish(&mut self, py: Python<'_>) -> PyResult<Finished> {
        self.hasher.seal().map_err(hashing_error)?;
        self.wait_until_idle(py, true)?;
        let finished = self.hasher.collect().map_err(hashing_error);
        self.release_retired_spans(py)?;
        let finished = finished?;
        Ok(Finished {
            size: finished.size,
            v1: PyBytes::new(py, &finished.v1).unbind(),
            roots: PyBytes::new(py, &finished.roots).unbind(),
            tail_leaves: PyBytes::new(py, &finished.tail_leaves).unbind(),
            leaves: PyBytes::new(py, &finished.leaves).unbind(),
            sha256: finished
                .sha256
                .iter()
                .map(|byte| format!("{byte:02x}"))
                .collect(),
        })
    }

    fn close(&mut self, py: Python<'_>) -> PyResult<()> {
        self.hasher.abort();
        self.wait_until_idle(py, false)?;
        self.release_retired_spans(py)
    }

    #[getter]
    fn spans_in_flight(&self) -> usize {
        self.hasher.spans_in_flight()
    }

    #[getter]
    fn size(&self) -> u64 {
        self.hasher.size()
    }

    #[getter]
    fn window(&self) -> usize {
        self.window
    }

    fn __enter__(slf: Py<Self>) -> Py<Self> {
        slf
    }

    #[pyo3(signature = (*_exception))]
    fn __exit__(&mut self, py: Python<'_>, _exception: &Bound<'_, PyAny>) -> PyResult<()> {
        self.close(py)
    }
}

impl Drop for FileHasher {
    fn drop(&mut self) {
        self.hasher.abort();
        Python::attach(|py| {
            let _ = self.wait_until_idle(py, false);
            if let Err(error) = self.release_retired_spans(py) {
                error.write_unraisable(py, None);
            }
        });
    }
}

pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<HashingPool>()?;
    module.add_class::<FileHasher>()?;
    module.add_class::<Committed>()?;
    module.add_class::<Finished>()?;
    module.add("DEFAULT_WINDOW", DEFAULT_WINDOW)?;
    module.add("LEAF_BYTES", pf_fastwork_core::LEAF_BYTES)?;
    Ok(())
}
