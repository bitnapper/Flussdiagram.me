//! Deterministic bounded waves. Region/GEOS index stay on the request thread.
//! Only owned OSM subsets and JSON cross threads; each thread creates its Store.
use super::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;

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
// dataset size. Integer arithmetic and fixed shares avoid timing-dependent OOMs.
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
impl Store {
    pub(super) fn parallel_model_batch(
        &mut self,
        key: &str,
        jobs: Vec<Job>,
        configuration: Value,
        include_graph: bool,
        workers: usize,
    ) -> Result<Value, String> {
        let epoch = Instant::now();
        let active = Arc::new(AtomicUsize::new(0));
        let peak = Arc::new(AtomicUsize::new(0));
        let mut results = Vec::with_capacity(jobs.len());
        for (wave_index, wave) in jobs.chunks(workers).enumerate() {
            // Charge the source/index, foreign values and previous results first.
            // Determine all shares before any model thread starts.
            let available = self
                .limit
                .saturating_sub(self.bytes)
                .saturating_sub(self.dataset_bytes)
                .saturating_sub(self.regional_bytes);
            let shares = wave.len();
            let mut tasks = Vec::with_capacity(shares);
            let mut outcomes: Vec<Option<Outcome>> = (0..shares).map(|_| None).collect();
            for (slot, job) in wave.iter().enumerate() {
                let started = Instant::now();
                let selected = self
                    .regional_select(key, &job.river_id)
                    .map(|selection| selection.materialize(&self.datasets[key].0));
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
            std::thread::scope(|scope| {
                let mut handles = Vec::with_capacity(tasks.len());
                for (slot, job, data, dataset_bytes, lane_limit, selection_seconds) in tasks {
                    let fallback = job.clone();
                    let current = Arc::clone(&active);
                    let peak = Arc::clone(&peak);
                    let configuration = &configuration;
                    let handle = std::thread::Builder::new().name(format!("river-model-{slot}"))
                        .spawn_scoped(scope, move || {
                            let started = epoch.elapsed().as_secs_f64();
                            let thread_id = format!("{:?}", std::thread::current().id());
                            let guard = Active::enter(current, &peak);
                            let mut outcome = catch_model(job.clone(), || {
                                // Construct non-Send geometry state only on its owning thread.
                                let mut local = Store::empty(lane_limit);
                                let dataset_key = format!("{}:dataset", job.save_as);
                                if let Err(message) = local.retain_dataset(dataset_key.clone(), data) {
                                    return error(job, "selection", message, selection_seconds);
                                }
                                match local.batch_model(job.clone(), dataset_key, configuration,
                                    include_graph, selection_seconds) {
                                    Ok(row) => {
                                        let model = local.values.remove(&job.save_as).map(|(v, _)| v);
                                        Outcome { job, row, model }
                                    }
                                    Err(message) => error(job, "worker", message, 0.0),
                                }
                            });
                            drop(guard);
                            outcome.row["parallel"] = json!({"wave":wave_index+1,"slot":slot,
                                "thread_id":thread_id,"lane_limit_bytes":lane_limit,"dataset_estimated_bytes":dataset_bytes,
                                "started_seconds":started,"finished_seconds":epoch.elapsed().as_secs_f64()});
                            outcome
                        });
                    match handle {
                        Ok(handle) => handles.push((slot, fallback, handle)),
                        Err(message) => {
                            outcomes[slot] = Some(error(
                                fallback,
                                "worker",
                                format!("native model thread start failed: {message}"),
                                0.0,
                            ))
                        }
                    }
                }
                for (slot, fallback, handle) in handles {
                    outcomes[slot] = Some(match handle.join() {
                        Ok(outcome) => outcome,
                        Err(_) => error(
                            fallback,
                            "worker",
                            "native model thread join failed".into(),
                            0.0,
                        ),
                    });
                }
            });
            debug_assert_eq!(active.load(Ordering::SeqCst), 0);
            // All threads are joined. Move outputs into the parent in input order.
            for outcome in outcomes {
                let mut outcome = outcome.ok_or("missing native model thread outcome")?;
                if let Some(value) = outcome.model {
                    match self.put(outcome.job.save_as.clone(), value) {
                        Ok(retained) => outcome.row["retained"] = retained,
                        Err(message) => {
                            outcome.row.as_object_mut().unwrap().remove("retained");
                            outcome.row["status"] = json!("error");
                            outcome.row["error"] = json!({"phase":"result","message":message});
                        }
                    }
                }
                results.push(outcome.row);
            }
        }
        Ok(
            json!({"schema_version":86,"execution":"parallel","jobs":results,
            "parallel":{"workers_requested":workers,"max_active_workers":peak.load(Ordering::SeqCst),
                "waves":jobs.len().div_ceil(workers),"budget_policy":"dataset_weighted_per_wave"}}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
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
