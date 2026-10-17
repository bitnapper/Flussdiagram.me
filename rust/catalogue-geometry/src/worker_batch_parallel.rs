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
            // Fixed per-lane shares make failures independent of thread timing.
            let available = self
                .limit
                .saturating_sub(self.bytes)
                .saturating_sub(self.dataset_bytes)
                .saturating_sub(self.regional_bytes);
            let shares = wave.len();
            let mut tasks = Vec::with_capacity(shares);
            let mut outcomes: Vec<Option<Outcome>> = (0..shares).map(|_| None).collect();
            for (slot, job) in wave.iter().enumerate() {
                let lane_limit = available / shares + usize::from(slot < available % shares);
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
                        if lane_limit == 0 || Self::estimated_dataset_bytes(&data) > lane_limit {
                            outcomes[slot] = Some(error(
                                job.clone(),
                                "selection",
                                "parallel lane dataset byte estimate limit exceeded".into(),
                                started.elapsed().as_secs_f64(),
                            ));
                        } else {
                            tasks.push((
                                slot,
                                job.clone(),
                                data,
                                lane_limit,
                                started.elapsed().as_secs_f64(),
                            ));
                        }
                    }
                }
            }
            std::thread::scope(|scope| {
                let mut handles = Vec::with_capacity(tasks.len());
                for (slot, job, data, lane_limit, selection_seconds) in tasks {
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
                                "thread_id":thread_id,"lane_limit_bytes":lane_limit,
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
                "waves":jobs.len().div_ceil(workers),"budget_policy":"equal_share_per_wave"}}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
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
