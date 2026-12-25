//! Deterministic bounded waves. Region/GEOS index stay on the request thread.
//! Only owned OSM subsets and JSON cross threads; every job creates a fresh Store.
use super::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{
    mpsc::{self, Receiver, SyncSender},
    Arc,
};
use std::thread::JoinHandle;

struct Outcome {
    job: Job,
    row: Value,
    model: Option<Value>,
}
struct Active {
    current: Arc<AtomicUsize>,
}
impl Active {
    fn enter(current: Arc<AtomicUsize>, peak: &AtomicUsize) -> Self {
        let count = current.fetch_add(1, Ordering::SeqCst) + 1;
        peak.fetch_max(count, Ordering::SeqCst);
        Self { current }
    }
}
impl Drop for Active {
    fn drop(&mut self) {
        self.current.fetch_sub(1, Ordering::SeqCst);
    }
}
fn error(job: Job, phase: &str, message: String, seconds: f64) -> Outcome {
    let row = json!({"river_id":job.river_id,"status":"error",
        "error":{"phase":phase,"message":message},"phase_seconds":{phase:seconds}});
    Outcome {
        job,
        row,
        model: None,
    }
}
fn catch_model(job: Job, run: impl FnOnce() -> Outcome) -> Outcome {
    match catch_unwind(AssertUnwindSafe(run)) {
        Ok(outcome) => outcome,
        Err(_) => error(job, "worker", "native model thread panicked".into(), 0.0),
    }
}
// Reserve datasets in input order, then weight remaining model headroom by
// dataset size. Integer arithmetic and fixed shares avoid timing-dependent budget failures.
fn lane_limits(available: usize, estimates: &[usize]) -> Vec<Option<usize>> {
    let mut remaining = available;
    let mut limits: Vec<_> = estimates
        .iter()
        .map(|&bytes| {
            let weight = bytes.max(1);
            if weight <= remaining {
                remaining -= weight;
                Some(weight)
            } else {
                None
            }
        })
        .collect();
    let total = available - remaining;
    if total == 0 {
        return limits;
    }
    let mut extras = remaining;
    for limit in limits.iter_mut().flatten() {
        // usize is at most 64 bits on supported targets; widen before multiplying.
        let extra = ((remaining as u128 * *limit as u128) / total as u128) as usize;
        *limit += extra;
        extras -= extra;
    }
    // Floor-division leaves fewer than one byte per admitted lane.
    for limit in limits.iter_mut().flatten().take(extras) {
        *limit += 1;
    }
    limits
}
struct Task {
    run: Arc<Run>,
    job: Job,
    data: crate::pbf::Imported,
    dataset_bytes: usize,
    lane_limit: usize,
    selection_seconds: f64,
    wave: usize,
}
struct Run {
    configuration: Value,
    options: Options,
    epoch: Instant,
    active: Arc<AtomicUsize>,
    peak: Arc<AtomicUsize>,
}
struct Lane {
    tx: Option<SyncSender<Task>>,
    rx: Receiver<Outcome>,
    handle: Option<JoinHandle<()>>,
}
impl Drop for Lane {
    fn drop(&mut self) {
        // Close input before joining, including early-return/unwind paths.
        // One buffered result per lane prevents shutdown waiting on the reader.
        self.tx.take();
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}
fn serve<T, R>(rx: Receiver<T>, tx: SyncSender<R>, mut run: impl FnMut(T) -> R) {
    while let Ok(task) = rx.recv() {
        if tx.send(run(task)).is_err() {
            break;
        }
    }
}
fn start_lane(slot: usize) -> Result<Lane, String> {
    let (tx, input) = mpsc::sync_channel(0);
    let (output, rx) = mpsc::sync_channel(1);
    let handle = std::thread::Builder::new()
        .name(format!("river-model-{slot}"))
        .spawn(move || serve(input, output, |task| model_task(task, slot)))
        .map_err(|message| format!("native model thread start failed: {message}"))?;
    Ok(Lane {
        tx: Some(tx),
        rx,
        handle: Some(handle),
    })
}
fn model_task(task: Task, slot: usize) -> Outcome {
    let Task {
        run,
        job,
        data,
        dataset_bytes,
        lane_limit,
        selection_seconds,
        wave,
    } = task;
    trace::emit(
        "worker_received",
        Some(&job.river_id),
        json!({"wave":wave,"slot":slot,
        "dataset_estimated_bytes":dataset_bytes,"lane_limit_bytes":lane_limit,
        "nodes":data.nodes.len(),"ways":data.ways.len(),"relations":data.relations.len()}),
    );
    let started = run.epoch.elapsed().as_secs_f64();
    let thread_id = format!("{:?}", std::thread::current().id());
    let guard = Active::enter(Arc::clone(&run.active), &run.peak);
    let mut outcome = catch_model(job.clone(), || {
        // Every job gets fresh non-Send state on its persistent owning thread.
        let mut local = Store::empty(lane_limit);
        let dataset_key = format!("{}:dataset", job.save_as);
        if let Err(message) = local.retain_dataset(dataset_key.clone(), data) {
            return error(job, "selection", message, selection_seconds);
        }
        match local.batch_model(
            job.clone(),
            dataset_key,
            &run.configuration,
            run.options,
            selection_seconds,
        ) {
            Ok(row) => {
                let model = local.values.remove(&job.save_as).map(|(v, _)| v);
                Outcome { job, row, model }
            }
            Err(message) => error(job, "worker", message, 0.0),
        }
    });
    trace::emit(
        "worker_finished",
        Some(&outcome.job.river_id),
        json!({"wave":wave,"slot":slot,
        "status":outcome.row["status"],"result_buffered":outcome.model.is_some()}),
    );
    drop(guard);
    outcome.row["parallel"] = json!({"wave":wave,"slot":slot,
        "thread_id":thread_id,"lane_limit_bytes":lane_limit,"dataset_estimated_bytes":dataset_bytes,
        "started_seconds":started,"finished_seconds":run.epoch.elapsed().as_secs_f64()});
    outcome
}
// Only the direct build opts into cross-batch thread reuse. Ordinary worker
// requests retain their existing per-batch lifetime and cleanup contract.
#[derive(Default)]
pub(crate) struct Pool {
    lanes: Vec<Option<Lane>>,
    failed_lanes: Vec<Option<String>>,
}
impl Pool {
    fn prepare(&mut self, count: usize) {
        self.lanes.resize_with(self.lanes.len().max(count), || None);
        self.failed_lanes.resize(self.lanes.len(), None);
        // A disconnected/failed lane may be retried on the next batch, just as
        // with the former fresh pool. Drop joins a terminated thread safely.
        for (lane, failure) in self.lanes.iter_mut().zip(&mut self.failed_lanes) {
            if failure.take().is_some() {
                lane.take();
            }
        }
    }
}
// Limit the combined node count before materializing an isolated wave.
// This is a working-set heuristic, independent of lane_limits accounting.
// A single oversized river still makes progress and runs alone.
const WAVE_NODES: usize = 512 * 1024;

fn wave_len(counts: impl Iterator<Item = usize>, workers: usize) -> usize {
    let mut remaining = WAVE_NODES;
    let mut len = 0;
    for nodes in counts.take(workers) {
        if nodes > remaining {
            return len.max(1);
        }
        remaining -= nodes;
        len += 1;
    }
    len
}

impl Store {
    pub(super) fn parallel_model_batch(
        &mut self,
        key: &str,
        jobs: Vec<Job>,
        configuration: Value,
        options: Options,
        workers: usize,
    ) -> Result<Value, String> {
        let run = Arc::new(Run {
            configuration,
            options,
            epoch: Instant::now(),
            active: Arc::new(AtomicUsize::new(0)),
            peak: Arc::new(AtomicUsize::new(0)),
        });
        let persistent = self.model_pool.is_some();
        let mut pool = self.model_pool.take().unwrap_or_default();
        pool.prepare(workers.min(jobs.len()));
        let result = (|| {
            let lanes = &mut pool.lanes;
            let failed_lanes = &mut pool.failed_lanes;
            let mut threads_started = 0;
            let mut results = Vec::with_capacity(jobs.len());
            let mut remaining = jobs.as_slice();
            let mut waves = 0;
            while !remaining.is_empty() {
                let width = if self.batch_inputs.is_empty() {
                    workers.min(remaining.len())
                } else {
                    wave_len(
                        remaining.iter().map(|job| {
                            self.batch_inputs
                                .get(&job.river_id)
                                .and_then(|input| input.as_ref().ok())
                                .map_or(0, |input| input.nodes)
                        }),
                        workers,
                    )
                };
                let (wave, rest) = remaining.split_at(width);
                remaining = rest;
                waves += 1;
                // Charge the source/index, foreign values and previous results first.
                // Determine all shares before any model thread starts.
                let available = self
                    .limit
                    .saturating_sub(self.bytes)
                    .saturating_sub(self.dataset_bytes)
                    .saturating_sub(self.regional_bytes)
                    .saturating_sub(self.area_bytes);
                let shares = wave.len();
                let mut tasks = Vec::with_capacity(shares);
                let mut outcomes: Vec<Option<Outcome>> = (0..shares).map(|_| None).collect();
                for (slot, job) in wave.iter().enumerate() {
                    let started = Instant::now();
                    let selected = self.model_input(key, &job.river_id);
                    match selected {
                        Err(message) => {
                            outcomes[slot] = Some(error(
                                job.clone(),
                                "selection",
                                message,
                                started.elapsed().as_secs_f64(),
                            ))
                        }
                        Ok(data) => {
                            let estimate = Self::estimated_dataset_bytes(&data);
                            trace::emit(
                                "subset_materialized",
                                Some(&job.river_id),
                                json!({
                                "wave":waves,"slot":slot,"dataset_estimated_bytes":estimate,
                                "nodes":data.nodes.len(),"ways":data.ways.len(),"relations":data.relations.len()}),
                            );
                            tasks.push((
                                slot,
                                job.clone(),
                                data,
                                estimate,
                                started.elapsed().as_secs_f64(),
                            ));
                        }
                    }
                }
                let estimates: Vec<_> = tasks.iter().map(|task| task.3).collect();
                trace::emit(
                    "wave_materialized",
                    None,
                    json!({"river_ids":wave.iter().map(|j|j.river_id.as_str()).collect::<Vec<_>>(),
                    "dataset_estimates":estimates,"available_estimated_bytes":available}),
                );
                let limits = lane_limits(available, &estimates);
                let tasks: Vec<_> = tasks
                    .into_iter()
                    .zip(limits)
                    .filter_map(
                        |((slot, job, data, estimate, seconds), limit)| match limit {
                            Some(limit) => Some((slot, job, data, estimate, limit, seconds)),
                            None => {
                                outcomes[slot] = Some(error(
                                    job,
                                    "selection",
                                    "parallel wave dataset byte estimate limit exceeded".into(),
                                    seconds,
                                ));
                                None
                            }
                        },
                    )
                    .collect();
                let mut pending = Vec::with_capacity(tasks.len());
                for (slot, job, data, dataset_bytes, lane_limit, selection_seconds) in tasks {
                    if lanes[slot].is_none() && failed_lanes[slot].is_none() {
                        match start_lane(slot) {
                            Ok(lane) => {
                                lanes[slot] = Some(lane);
                                threads_started += 1;
                            }
                            Err(message) => failed_lanes[slot] = Some(message),
                        }
                    }
                    if let Some(message) = &failed_lanes[slot] {
                        outcomes[slot] = Some(error(job, "worker", message.clone(), 0.0));
                        continue;
                    }
                    let lane = lanes[slot].as_ref().unwrap();
                    let fallback = job.clone();
                    let task = Task {
                        run: Arc::clone(&run),
                        job,
                        data,
                        dataset_bytes,
                        lane_limit,
                        selection_seconds,
                        wave: waves,
                    };
                    if lane.tx.as_ref().unwrap().send(task).is_err() {
                        let message = "native model thread input disconnected".to_string();
                        failed_lanes[slot] = Some(message.clone());
                        outcomes[slot] = Some(error(fallback, "worker", message, 0.0));
                    } else {
                        pending.push((slot, fallback));
                    }
                }
                for (slot, fallback) in pending {
                    outcomes[slot] = Some(match lanes[slot].as_ref().unwrap().rx.recv() {
                        Ok(outcome) => outcome,
                        Err(_) => {
                            let message = "native model thread output disconnected".to_string();
                            failed_lanes[slot] = Some(message.clone());
                            error(fallback, "worker", message, 0.0)
                        }
                    });
                }
                trace::snapshot("wave_workers_finished", None, self);
                debug_assert_eq!(run.active.load(Ordering::SeqCst), 0);
                // All jobs finished; threads wait without model state. Commit in input order.
                for outcome in outcomes {
                    let mut outcome = outcome.ok_or("missing native model thread outcome")?;
                    if let Some(value) = outcome.model {
                        match self.put(outcome.job.save_as.clone(), value) {
                            Ok(retained) => outcome.row["retained"] = retained,
                            Err(message) => {
                                outcome.row.as_object_mut().unwrap().remove("retained");
                                outcome.row.as_object_mut().unwrap().remove("qa");
                                if outcome
                                    .row
                                    .as_object_mut()
                                    .unwrap()
                                    .remove("publication")
                                    .is_some()
                                {
                                    let _ = std::fs::remove_file(
                                        &outcome.job.publication.as_ref().unwrap().output_path,
                                    );
                                }
                                if outcome
                                    .row
                                    .as_object_mut()
                                    .unwrap()
                                    .remove("geojson")
                                    .is_some()
                                {
                                    let _ = std::fs::remove_file(
                                        outcome
                                            .job
                                            .publication
                                            .as_ref()
                                            .unwrap()
                                            .geojson_output_path
                                            .as_ref()
                                            .unwrap(),
                                    );
                                }
                                if outcome
                                    .row
                                    .as_object_mut()
                                    .unwrap()
                                    .remove("metadata")
                                    .is_some()
                                {
                                    let _ = std::fs::remove_file(
                                        outcome
                                            .job
                                            .publication
                                            .as_ref()
                                            .unwrap()
                                            .metadata_output_path
                                            .as_ref()
                                            .unwrap(),
                                    );
                                }
                                outcome.row["status"] = json!("error");
                                outcome.row["error"] = json!({"phase":"result","message":message});
                            }
                        }
                    }
                    results.push(outcome.row);
                }
            }
            trace::snapshot("batch_results_retained", None, self);
            let pool_threads = lanes.iter().filter(|lane| lane.is_some()).count();
            Ok(
                json!({"schema_version":if options.prepare_metadata {123} else if options.prepare_geojson {120} else if options.prepare_publication {119} else if options.prepare_qa {118} else {86},"execution":"parallel","jobs":results,
            "parallel":{"workers_requested":workers,"max_active_workers":run.peak.load(Ordering::SeqCst),
                "threads_started":threads_started,"pool_threads":pool_threads,
                "thread_policy":if persistent {"reuse_per_build"} else {"reuse_per_batch"},
                "waves":waves,"budget_policy":"dataset_weighted_per_wave"}}),
            )
        })();
        if persistent {
            self.model_pool = Some(pool);
        } // Otherwise drop and join the ephemeral pool before replying.
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn node_budget_splits_before_loading_and_always_makes_progress() {
        let widths = |mut counts: &[usize], workers| {
            let mut result = Vec::new();
            while !counts.is_empty() {
                let n = wave_len(counts.iter().copied(), workers);
                assert!(n > 0);
                result.push(n);
                counts = &counts[n..];
            }
            result
        };
        assert_eq!(widths(&[520585, 7160, 10011, 272323], 4), [1, 3]);
        assert_eq!(widths(&[1, 2, 3, 4, 5], 2), [2, 2, 1]);
        assert_eq!(widths(&[1, WAVE_NODES - 1, 1], 4), [2, 1]);
        assert_eq!(widths(&[usize::MAX, 1, 0, usize::MAX], 4), [1, 2, 1]);
        assert_eq!(widths(&[0, 0, 0, 0], 4), [4]);
    }

    #[test]
    fn channel_runner_reuses_thread_after_caught_job_panic() {
        std::thread::scope(|scope| {
            let (tx, input) = mpsc::sync_channel(0);
            let (output, rx) = mpsc::sync_channel(1);
            let current = Arc::new(AtomicUsize::new(0));
            let thread_current = Arc::clone(&current);
            let peak = AtomicUsize::new(0);
            let handle = scope.spawn(move || {
                serve(input, output, |job: Job| {
                    let mut outcome = catch_model(job.clone(), || {
                        let _guard = Active::enter(Arc::clone(&thread_current), &peak);
                        if job.river_id == "PANIC" {
                            panic!("deliberate lane failure");
                        }
                        error(job, "test", "next job reached".into(), 0.0)
                    });
                    outcome.row["thread_id"] = json!(format!("{:?}", std::thread::current().id()));
                    outcome
                })
            });
            let mut ids = Vec::new();
            for id in ["PANIC", "NEXT"] {
                tx.send(Job {
                    river_id: id.into(),
                    publication: None,
                    save_as: id.into(),
                })
                .unwrap();
                let result = rx.recv().unwrap();
                assert_eq!(result.row["river_id"], id);
                assert_eq!(
                    result.row["error"]["phase"],
                    if id == "PANIC" { "worker" } else { "test" }
                );
                ids.push(result.row["thread_id"].clone());
                assert_eq!(current.load(Ordering::SeqCst), 0);
            }
            assert_eq!(ids[0], ids[1]);
            drop(tx);
            handle.join().unwrap();
        });
    }
    #[test]
    fn lane_drop_closes_input_and_joins_with_unread_buffered_result() {
        std::thread::scope(|_scope| {
            let (tx, input) = mpsc::sync_channel::<Task>(0);
            let (output, rx) = mpsc::sync_channel(1);
            let joined = Arc::new(AtomicUsize::new(0));
            let thread_joined = Arc::clone(&joined);
            let handle = std::thread::spawn(move || {
                output
                    .send(error(
                        Job {
                            river_id: "BUFFERED".into(),
                            publication: None,
                            save_as: "test".into(),
                        },
                        "test",
                        "buffered".into(),
                        0.0,
                    ))
                    .ok();
                assert!(input.recv().is_err());
                thread_joined.store(1, Ordering::SeqCst);
            });
            let result = catch_unwind(AssertUnwindSafe(|| {
                let _lane = Lane {
                    tx: Some(tx),
                    rx,
                    handle: Some(handle),
                };
                panic!("deliberate parent unwind");
            }));
            assert!(result.is_err());
            assert_eq!(joined.load(Ordering::SeqCst), 1);
        });
    }
    #[test]
    fn lane_drop_joins_panicked_worker_without_propagating_scope_panic() {
        std::thread::scope(|_scope| {
            let (tx, input) = mpsc::sync_channel::<Task>(0);
            let (output, rx) = mpsc::sync_channel::<Outcome>(1);
            let handle = std::thread::spawn(move || {
                drop(input);
                drop(output);
                panic!("deliberate worker termination");
            });
            let lane = Lane {
                tx: Some(tx),
                rx,
                handle: Some(handle),
            };
            assert!(lane.rx.recv().is_err());
            drop(lane);
        });
    }
    #[test]
    fn weighted_shares_admit_large_dataset_and_conserve_budget() {
        assert_eq!(lane_limits(100, &[60, 10]), vec![Some(86), Some(14)]);
        assert_eq!(lane_limits(101, &[10, 10]), vec![Some(51), Some(50)]);
    }
    #[test]
    fn admission_skips_oversized_dataset_without_blocking_later_jobs() {
        assert_eq!(
            lane_limits(100, &[101, 60, 50, 10]),
            vec![None, Some(86), None, Some(14)]
        );
        assert_eq!(lane_limits(0, &[0, 1]), vec![None, None]);
        assert_eq!(lane_limits(5, &[]), vec![]);
        assert_eq!(lane_limits(5, &[0, 0]), vec![Some(3), Some(2)]);
    }
    #[test]
    fn weighted_shares_do_not_overflow() {
        let max = usize::MAX;
        assert_eq!(lane_limits(max, &[max, 1]), vec![Some(max), None]);
        let limits = lane_limits(max, &[max / 2, max / 2]);
        assert_eq!(limits.iter().flatten().sum::<usize>(), max);
    }
    #[test]
    fn exhaustive_small_budgets_conserve_and_cover_admitted_datasets() {
        for a in 0..7 {
            for b in 0..7 {
                for c in 0..7 {
                    for available in 0..40 {
                        let estimates = [a, b, c];
                        let limits = lane_limits(available, &estimates);
                        let mut remaining = available;
                        for (&estimate, limit) in estimates.iter().zip(&limits) {
                            let weight = estimate.max(1);
                            assert_eq!(limit.is_some(), weight <= remaining);
                            if let Some(limit) = limit {
                                assert!(*limit >= weight);
                                remaining -= weight;
                            }
                        }
                        let sum: usize = limits.iter().flatten().sum();
                        assert_eq!(
                            sum,
                            if limits.iter().any(Option::is_some) {
                                available
                            } else {
                                0
                            }
                        );
                        assert_eq!(limits, lane_limits(available, &estimates));
                    }
                }
            }
        }
    }
    #[test]
    fn panic_releases_active_guard_and_preserves_identity() {
        let current = Arc::new(AtomicUsize::new(0));
        let peak = AtomicUsize::new(0);
        let job = Job {
            river_id: "QTEST".into(),
            publication: None,
            save_as: "result".into(),
        };
        let outcome = catch_model(job, || {
            let _guard = Active::enter(Arc::clone(&current), &peak);
            panic!("deliberate model failure")
        });
        assert_eq!(current.load(Ordering::SeqCst), 0);
        assert_eq!(peak.load(Ordering::SeqCst), 1);
        assert_eq!(outcome.row["river_id"], "QTEST");
        assert_eq!(outcome.row["error"]["phase"], "worker");
        assert!(outcome.model.is_none());
    }
}
