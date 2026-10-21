//! Bounded native model threads; memory estimates are not an RSS limit.
use super::*;

pub(super) fn validate(jobs: &Value) -> bool {
    jobs == "auto" || jobs.as_u64().is_some_and(|n| (1..=32).contains(&n))
}
fn memory() -> Option<f64> {
    let mut candidates = Vec::new();
    if let Ok(text) = fs::read_to_string("/proc/meminfo") {
        if let Some(v) = text.lines().find_map(|s| {
            s.strip_prefix("MemAvailable:")
                .and_then(|s| s.split_whitespace().next())
                .and_then(|s| s.parse::<f64>().ok())
        }) {
            candidates.push(v / 1024.0);
        }
    }
    for (limit, usage) in [
        ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
        (
            "/sys/fs/cgroup/memory/memory.limit_in_bytes",
            "/sys/fs/cgroup/memory/memory.usage_in_bytes",
        ),
    ] {
        let values = fs::read_to_string(limit)
            .ok()
            .zip(fs::read_to_string(usage).ok())
            .and_then(|(a, b)| {
                Some((a.trim().parse::<u64>().ok()?, b.trim().parse::<u64>().ok()?))
            });
        if let Some((a, b)) = values {
            if a > 0 && a < 1 << 60 {
                candidates.push(a.saturating_sub(b) as f64 / 1048576.0);
                break;
            }
        }
    }
    candidates
        .into_iter()
        .filter(|v| v.is_finite() && *v >= 0.0)
        .reduce(f64::min)
}
fn resolve(jobs: &Value, count: usize, cpus: usize, memory: Option<f64>) -> (usize, Value) {
    if let Some(n) = jobs.as_u64() {
        return (
            (n as usize).min(count.max(1)),
            json!({"mode":"explicit","requested":n}),
        );
    }
    let cpu = cpus.saturating_sub(1).max(1);
    let ram = memory.map(|m| (((m - 1024.0).max(0.0) / 512.0) as usize).max(1));
    let workers = 4.min(cpu).min(count.max(1)).min(ram.unwrap_or(usize::MAX));
    (
        workers,
        json!({"mode":"auto","cpu_count":cpus,"cpu_limit":cpu,
        "task_limit":count.max(1),"hard_limit":4,"available_memory_mib":memory,
        "memory_reserve_mib":1024,"worker_memory_mib":512,"memory_limit":ram}),
    )
}
pub(super) fn host(jobs: &Value, count: usize) -> (usize, Value) {
    resolve(
        jobs,
        count,
        std::thread::available_parallelism().map_or(1, usize::from),
        memory(),
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn scheduling_limits_and_unknown_ram() {
        for cpus in 0..8 {
            for tasks in 0..8 {
                for memory in [None, Some(0.0), Some(1536.0), Some(2048.0), Some(16384.0)] {
                    let (n, r) = resolve(&json!("auto"), tasks, cpus, memory);
                    assert!((1..=4).contains(&n));
                    assert!(n <= tasks.max(1) && n <= cpus.saturating_sub(1).max(1));
                    if let Some(m) = r["memory_limit"].as_u64() {
                        assert!(n <= m as usize);
                    }
                }
            }
        }
        assert_eq!(resolve(&json!(14), 2, 1, Some(0.0)).0, 2);
        assert_eq!(resolve(&json!("auto"), 8, 8, Some(2048.0)).0, 2);
        assert_eq!(resolve(&json!("auto"), 8, 8, None).0, 4);
    }
}
