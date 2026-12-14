use std::collections::VecDeque;
use std::io;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::thread::{Builder, JoinHandle};

use crate::ports::{Executor, ExecutorClosed, Lane, Task};

#[derive(Default)]
struct Waiting {
    tasks: VecDeque<Task>,
    closed: bool,
}

#[derive(Default)]
struct Queue {
    waiting: Mutex<Waiting>,
    arrived: Condvar,
}

impl Queue {
    fn waiting(&self) -> MutexGuard<'_, Waiting> {
        self.waiting.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn push(&self, task: Task) -> Result<(), ExecutorClosed> {
        let mut waiting = self.waiting();
        if waiting.closed {
            return Err(ExecutorClosed);
        }
        waiting.tasks.push_back(task);
        drop(waiting);
        self.arrived.notify_one();
        Ok(())
    }

    fn next(&self) -> Option<Task> {
        let mut waiting = self.waiting();
        loop {
            if let Some(task) = waiting.tasks.pop_front() {
                return Some(task);
            }
            if waiting.closed {
                return None;
            }
            waiting = self
                .arrived
                .wait(waiting)
                .unwrap_or_else(PoisonError::into_inner);
        }
    }

    fn serve(&self) {
        while let Some(task) = self.next() {
            let _ = catch_unwind(AssertUnwindSafe(task));
        }
    }

    fn close(&self) {
        self.waiting().closed = true;
        self.arrived.notify_all();
    }
}

pub struct ThreadPool {
    any_order: Arc<Queue>,
    whole_file: Arc<Queue>,
    v1_pieces: Arc<Queue>,
    threads: Mutex<Vec<JoinHandle<()>>>,
    workers: usize,
}

impl ThreadPool {
    pub fn start(workers: usize, thread_name_prefix: &str) -> io::Result<Self> {
        if workers == 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "a hashing pool needs at least one worker",
            ));
        }
        let pool = Self {
            any_order: Arc::default(),
            whole_file: Arc::default(),
            v1_pieces: Arc::default(),
            threads: Mutex::new(Vec::new()),
            workers,
        };
        let mut serving = vec![
            (
                format!("{thread_name_prefix}-whole"),
                pool.whole_file.clone(),
            ),
            (format!("{thread_name_prefix}-v1"), pool.v1_pieces.clone()),
        ];
        for worker in 0..workers {
            serving.push((
                format!("{thread_name_prefix}-{worker}"),
                pool.any_order.clone(),
            ));
        }
        for (name, queue) in serving {
            let thread = Builder::new().name(name).spawn(move || queue.serve())?;
            pool.threads().push(thread);
        }
        Ok(pool)
    }

    fn threads(&self) -> MutexGuard<'_, Vec<JoinHandle<()>>> {
        self.threads.lock().unwrap_or_else(PoisonError::into_inner)
    }

    pub fn workers(&self) -> usize {
        self.workers
    }

    pub fn close(&self) {
        for queue in [&self.any_order, &self.whole_file, &self.v1_pieces] {
            queue.close();
        }
        let threads = std::mem::take(&mut *self.threads());
        for thread in threads {
            let _ = thread.join();
        }
    }
}

impl Executor for ThreadPool {
    fn run_in_any_order(&self, task: Task) -> Result<(), ExecutorClosed> {
        self.any_order.push(task)
    }

    fn run_in_order(&self, lane: Lane, task: Task) -> Result<(), ExecutorClosed> {
        match lane {
            Lane::WholeFile => self.whole_file.push(task),
            Lane::V1Pieces => self.v1_pieces.push(task),
        }
    }
}

impl Drop for ThreadPool {
    fn drop(&mut self) {
        self.close();
    }
}
