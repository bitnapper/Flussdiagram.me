//! Opt-in process-wide memory snapshots, never attributed to an individual thread.
use super::*;
use std::sync::OnceLock;

pub(crate) fn enabled() -> bool {
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED
        .get_or_init(|| std::env::var("FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY").as_deref() == Ok("1"))
}

/// Measurements are process-wide and may overlap work on other threads.
/// Disabled tracing does not read the clock, /proc, or serialize diagnostics.
pub(crate) fn feature_step<T>(
    step: &str,
    river_id: Option<&str>,
    operation: impl FnOnce() -> Result<T, String>,
) -> Result<T, String> {
    if !enabled() {
        return operation();
    }
    emit("features_step_begin", river_id, json!({"step":step}));
    let started = Instant::now();
    let result = operation();
    let seconds = started.elapsed().as_secs_f64();
    emit(
        "features_step_end",
        river_id,
        json!({"step":step,"seconds":seconds,"status":if result.is_ok() {"ok"} else {"error"}}),
    );
    result
}

#[cfg(any(test, not(target_os = "macos")))]
fn process(status: &str) -> Value {
    let mut values = serde_json::Map::new();
    for (field, name) in [
        ("VmRSS:", "rss_kib"),
        ("VmHWM:", "peak_rss_kib"),
        ("VmSwap:", "swap_kib"),
    ] {
        for line in status.lines() {
            let mut parts = line.split_whitespace();
            if parts.next() == Some(field) {
                if let (Some(value), Some("kB")) = (
                    parts.next().and_then(|n| n.parse::<u64>().ok()),
                    parts.next(),
                ) {
                    values.insert(name.into(), json!(value));
                }
                break;
            }
        }
    }
    Value::Object(values)
}

pub(crate) fn emit(event: &str, river_id: Option<&str>, details: Value) {
    if !enabled() {
        return;
    }
    static EPOCH: OnceLock<Instant> = OnceLock::new();
    let elapsed = EPOCH.get_or_init(Instant::now).elapsed().as_secs_f64();
    #[cfg(target_os = "macos")]
    let memory = super::super::native_build::memory::resident_kib()
        .map(|(rss, peak)| {
            static HEAP: OnceLock<bool> = OnceLock::new();
            if !*HEAP.get_or_init(|| std::env::var("FLUSSDIAGRAMME_TRACE_HEAP").as_deref() == Ok("1")) {
                return json!({"rss_kib":rss,"peak_rss_kib":peak});
            }
            let (used, allocated) = super::super::native_build::memory::heap_bytes();
            json!({"rss_kib":rss,"peak_rss_kib":peak,"heap_used_bytes":used,"heap_allocated_bytes":allocated})
        })
        .unwrap_or_else(|| json!({}));
    #[cfg(not(target_os = "macos"))]
    let memory = std::fs::read_to_string("/proc/self/status")
        .map(|s| process(&s))
        .unwrap_or_else(|_| json!({}));
    eprintln!(
        "Rust: memory trace {}",
        json!({"event":event,"river_id":river_id,
        "elapsed_seconds":elapsed,"thread":format!("{:?}", std::thread::current().id()),
        "process":memory,"details":details})
    );
}

pub(crate) fn snapshot(event: &str, river_id: Option<&str>, store: &Store) {
    if !enabled() {
        return;
    }
    emit(
        event,
        river_id,
        json!({"store_json_serialized_bytes":store.bytes,
        "store_dataset_estimated_bytes":store.dataset_bytes,
        "store_regional_estimated_bytes":store.regional_bytes,
        "store_area_estimated_bytes":store.area_bytes,
        "store_values":store.values.len(),"store_datasets":store.datasets.len()}),
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn process_counters_keep_units_and_ignore_virtual_size() {
        assert_eq!(
            process("VmSize: 999 kB\nVmRSS: 2048 kB\nVmHWM: 4096 kB\nVmSwap: 7 kB\n"),
            json!({"rss_kib":2048,"peak_rss_kib":4096,"swap_kib":7})
        );
        assert_eq!(process("VmRSS: bad kB\nVmSwap: 5 MB\n"), json!({}));
    }
}
