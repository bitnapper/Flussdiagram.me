//! Bounded live timing aggregates; worker sums are not batch wall time.
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Default)]
pub(super) struct Timings {
    wall: BTreeMap<String, f64>,
    jobs: BTreeMap<String, f64>,
    window_wall: BTreeMap<String, f64>,
    window_jobs: BTreeMap<String, f64>,
    pub(super) rendered: usize,
    pub(super) failed: usize,
}
impl Timings {
    pub(super) fn wall(&mut self, name: &str, seconds: f64) {
        *self.wall.entry(name.into()).or_default() += seconds;
        *self.window_wall.entry(name.into()).or_default() += seconds;
    }
    pub(super) fn row(&mut self, row: &Value) {
        self.rendered += usize::from(row["status"] == "ok");
        self.failed += usize::from(row["status"] == "error");
        if row["cache_status"] == "reused" {
            return;
        }
        if let Some(phases) = row["phase_seconds"].as_object() {
            for (name, seconds) in phases {
                if let Some(seconds) = seconds.as_f64().filter(|s| s.is_finite() && *s >= 0.0) {
                    *self.jobs.entry(name.clone()).or_default() += seconds;
                    *self.window_jobs.entry(name.clone()).or_default() += seconds;
                }
            }
        }
    }
    pub(super) fn report(&self) -> Value {
        json!({"wall_seconds":self.wall,"job_phase_seconds":self.jobs})
    }
    pub(super) fn take_window(&mut self) -> Value {
        json!({"wall_seconds":std::mem::take(&mut self.window_wall),
            "job_phase_seconds":std::mem::take(&mut self.window_jobs)})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn windows_reset_but_totals_and_status_counts_remain() {
        let mut t = Timings::default();
        t.wall("model_batch", 2.0);
        t.row(&json!({"status":"ok","phase_seconds":{"start":3.0}}));
        t.row(&json!({"status":"error","phase_seconds":{"start":1.0}}));
        t.row(&json!({"status":"deferred"}));
        t.row(&json!({"status":"review_required"}));
        t.row(&json!({"status":"ok","cache_status":"reused","phase_seconds":{"start":99.0}}));
        assert_eq!((t.rendered, t.failed), (2, 1));
        assert_eq!(
            t.take_window(),
            json!({"wall_seconds":{"model_batch":2.0},"job_phase_seconds":{"start":4.0}})
        );
        assert_eq!(
            t.take_window(),
            json!({"wall_seconds":{},"job_phase_seconds":{}})
        );
        t.wall("model_batch", 1.0);
        t.row(&json!({"status":"ok","phase_seconds":{"start":2.0,"bad":-1.0}}));
        assert_eq!(
            t.report(),
            json!({"wall_seconds":{"model_batch":3.0},"job_phase_seconds":{"start":6.0}})
        );
    }
}
