use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Barrier, Mutex};
use std::time::Duration;

use pf_fastwork_core::adapters::thread_pool::ThreadPool;
use pf_fastwork_core::{Executor, ExecutorClosed, Lane};

fn threads_named(prefix: &str) -> usize {
    std::fs::read_dir("/proc/self/task")
        .map(|tasks| {
            tasks
                .filter_map(|task| std::fs::read_to_string(task.ok()?.path().join("comm")).ok())
                .filter(|name| name.starts_with(prefix))
                .count()
        })
        .unwrap_or(0)
}

#[test]
fn lane_tasks_run_one_at_a_time_in_submission_order() {
    let pool = ThreadPool::start(4, "pf-order").unwrap();
    let seen = Arc::new(Mutex::new(Vec::new()));
    for lane in [Lane::WholeFile, Lane::V1Pieces] {
        for index in 0..500 {
            let seen = seen.clone();
            pool.run_in_order(
                lane,
                Box::new(move || seen.lock().unwrap().push((lane, index))),
            )
            .unwrap();
        }
    }
    pool.close();
    let seen = seen.lock().unwrap();
    for lane in [Lane::WholeFile, Lane::V1Pieces] {
        let order: Vec<usize> = seen
            .iter()
            .filter(|(seen_lane, _)| *seen_lane == lane)
            .map(|(_, index)| *index)
            .collect();
        assert_eq!(order, (0..500).collect::<Vec<_>>());
    }
}

#[test]
fn any_order_tasks_run_on_every_worker_at_once() {
    let workers = 4;
    let pool = ThreadPool::start(workers, "pf-wide").unwrap();
    let together = Arc::new(Barrier::new(workers));
    let (done, finished) = mpsc::channel();
    for _ in 0..workers {
        let (together, done) = (together.clone(), done.clone());
        pool.run_in_any_order(Box::new(move || {
            together.wait();
            done.send(()).unwrap();
        }))
        .unwrap();
    }
    for _ in 0..workers {
        finished.recv_timeout(Duration::from_secs(20)).unwrap();
    }
}

#[test]
fn the_two_lanes_and_the_workers_do_not_wait_for_each_other() {
    let pool = ThreadPool::start(1, "pf-apart").unwrap();
    let together = Arc::new(Barrier::new(3));
    let (done, finished) = mpsc::channel();
    let meet = |together: Arc<Barrier>, done: mpsc::Sender<()>| {
        Box::new(move || {
            together.wait();
            done.send(()).unwrap();
        })
    };
    pool.run_in_order(Lane::WholeFile, meet(together.clone(), done.clone()))
        .unwrap();
    pool.run_in_order(Lane::V1Pieces, meet(together.clone(), done.clone()))
        .unwrap();
    pool.run_in_any_order(meet(together, done)).unwrap();
    for _ in 0..3 {
        finished.recv_timeout(Duration::from_secs(20)).unwrap();
    }
}

#[test]
fn close_runs_what_was_accepted_joins_every_thread_and_refuses_new_tasks() {
    let pool = ThreadPool::start(3, "pf-closing").unwrap();
    assert_eq!(pool.workers(), 3);
    assert_eq!(threads_named("pf-closing"), 5);
    let ran = Arc::new(AtomicUsize::new(0));
    for _ in 0..200 {
        let ran = ran.clone();
        pool.run_in_any_order(Box::new(move || {
            ran.fetch_add(1, Ordering::SeqCst);
        }))
        .unwrap();
    }
    pool.close();
    assert_eq!(ran.load(Ordering::SeqCst), 200);
    assert_eq!(threads_named("pf-closing"), 0);
    assert_eq!(pool.run_in_any_order(Box::new(|| ())), Err(ExecutorClosed));
    assert_eq!(
        pool.run_in_order(Lane::WholeFile, Box::new(|| ())),
        Err(ExecutorClosed)
    );
    pool.close();
}

#[test]
fn dropping_the_pool_joins_every_thread() {
    let pool = ThreadPool::start(2, "pf-dropped").unwrap();
    assert_eq!(threads_named("pf-dropped"), 4);
    drop(pool);
    assert_eq!(threads_named("pf-dropped"), 0);
}

#[test]
fn a_panicking_task_does_not_take_its_thread_down() {
    let pool = ThreadPool::start(1, "pf-sturdy").unwrap();
    let (done, finished) = mpsc::channel();
    pool.run_in_any_order(Box::new(|| panic!("deliberate")))
        .unwrap();
    pool.run_in_order(Lane::WholeFile, Box::new(|| panic!("deliberate")))
        .unwrap();
    let after_worker = done.clone();
    pool.run_in_any_order(Box::new(move || after_worker.send(()).unwrap()))
        .unwrap();
    pool.run_in_order(Lane::WholeFile, Box::new(move || done.send(()).unwrap()))
        .unwrap();
    for _ in 0..2 {
        finished.recv_timeout(Duration::from_secs(20)).unwrap();
    }
}

#[test]
fn a_pool_without_workers_is_refused() {
    assert!(ThreadPool::start(0, "pf-none").is_err());
}
