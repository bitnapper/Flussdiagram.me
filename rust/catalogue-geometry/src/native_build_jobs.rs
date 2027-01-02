//! Bounded native model and verification threads; memory estimates are not an RSS limit.
use super::*;

pub(super) fn validate(jobs: &Value) -> bool {
    jobs == "auto" || jobs.as_u64().is_some_and(|n| (1..=32).contains(&n))
}
#[cfg(any(test, target_os = "macos"))]
fn macos_mib(free: u32, speculative: u32, inactive: u32, page_size: usize) -> Option<f64> {
    // Match vm_stat's "Pages free": Mach includes speculative pages in free_count.
    let pages = u64::from(free.saturating_sub(speculative)) + u64::from(inactive);
    (page_size > 0).then_some(pages as f64 * page_size as f64 / 1048576.0)
}

#[cfg(target_os = "macos")]
fn memory() -> Option<f64> {
    use mach2::{
        host_info::{HOST_VM_INFO64_COUNT, HOST_VM_INFO64_REV2_COUNT},
        kern_return::KERN_SUCCESS,
        mach_host::host_statistics64,
        mach_init::mach_host_self,
        mach_port::mach_port_deallocate,
        traps::mach_task_self,
        vm_page_size::vm_kernel_page_size,
        vm_statistics::vm_statistics64,
    };
    const HOST_VM_INFO64: i32 = 4; // mach/host_info.h
    let mut stats = vm_statistics64::default();
    let mut count = HOST_VM_INFO64_COUNT;
    // SAFETY: the flavor and word count match the initialized buffer. Release
    // the host send right even on error. Older kernels may return fewer fields.
    unsafe {
        let host = mach_host_self();
        let result = host_statistics64(
            host,
            HOST_VM_INFO64,
            std::ptr::addr_of_mut!(stats).cast(),
            &mut count,
        );
        mach_port_deallocate(mach_task_self(), host);
        if result != KERN_SUCCESS || count < HOST_VM_INFO64_REV2_COUNT {
            return None;
        }
        macos_mib(
            stats.free_count,
            stats.speculative_count,
            stats.inactive_count,
            vm_kernel_page_size,
        )
    }
}

#[cfg(not(target_os = "macos"))]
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
const MODEL_MIB: usize = 512;
// Verification shares the hardlink cache. Each walker has a 64 KiB read
// buffer and spools groups above 256 KiB to disk. Allow room for directory
// entries and allocator overhead even on trees larger than D-A-CH.
const VERIFY_MIB: usize = 64;

fn resolve(
    jobs: &Value,
    count: usize,
    cpus: usize,
    memory: Option<f64>,
    worker_mib: usize,
) -> (usize, Value) {
    if let Some(n) = jobs.as_u64() {
        return (
            (n as usize).min(count.max(1)),
            json!({"mode":"explicit","requested":n}),
        );
    }
    let cpu = cpus.saturating_sub(1).max(1);
    let ram = memory.map(|m| (((m - 1024.0).max(0.0) / worker_mib as f64) as usize).max(1));
    let workers = 4.min(cpu).min(count.max(1)).min(ram.unwrap_or(usize::MAX));
    (
        workers,
        json!({"mode":"auto","cpu_count":cpus,"cpu_limit":cpu,
        "task_limit":count.max(1),"hard_limit":4,"available_memory_mib":memory,
        "memory_reserve_mib":1024,"worker_memory_mib":worker_mib,"memory_limit":ram}),
    )
}
pub(super) fn host(jobs: &Value, count: usize) -> (usize, Value) {
    host_limits(jobs, count, MODEL_MIB)
}

pub(super) fn verification(jobs: &Value) -> usize {
    host_limits(jobs, 4, VERIFY_MIB).0
}

fn host_limits(jobs: &Value, count: usize, worker_mib: usize) -> (usize, Value) {
    resolve(
        jobs,
        count,
        std::thread::available_parallelism().map_or(1, usize::from),
        if jobs == "auto" { memory() } else { None },
        worker_mib,
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn macos_page_counts_limit_auto_workers() {
        for size in [4096, 16384] {
            let pages = (1024 * 1024 / size) as u32;
            let available = macos_mib(1024 * pages, 512 * pages, 1536 * pages, size);
            assert_eq!(available, Some(2048.0));
            assert_eq!(resolve(&json!("auto"), 8, 8, available, MODEL_MIB).0, 2);
            assert_eq!(resolve(&json!(4), 8, 8, available, MODEL_MIB).0, 4);
        }
        assert_eq!(macos_mib(0, 1, 0, 4096), Some(0.0));
        assert_eq!(macos_mib(100, 0, 100, 0), None);
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_host_reports_memory_for_auto_jobs() {
        let (workers, limits) = host(&json!("auto"), 8);
        assert!(limits["available_memory_mib"].is_number(), "{limits}");
        assert!(workers <= limits["memory_limit"].as_u64().unwrap() as usize);
    }

    #[test]
    fn verification_limits_are_independent_of_model_memory() {
        let auto = |cpus, memory| resolve(&json!("auto"), 4, cpus, memory, VERIFY_MIB).0;
        assert_eq!(auto(8, Some(0.0)), 1);
        assert_eq!(auto(8, Some(1151.0)), 1);
        assert_eq!(auto(8, Some(1152.0)), 2);
        assert_eq!(auto(8, Some(1279.0)), 3);
        assert_eq!(auto(8, Some(1280.0)), 4);
        assert_eq!(auto(3, Some(2048.0)), 2);
        assert_eq!(auto(8, None), 4);
        assert_eq!(verification(&json!(1)), 1);
        assert_eq!(verification(&json!(32)), 4);
    }

    #[test]
    fn scheduling_limits_and_unknown_ram() {
        for cpus in 0..8 {
            for tasks in 0..8 {
                for memory in [None, Some(0.0), Some(1536.0), Some(2048.0), Some(16384.0)] {
                    let (n, r) = resolve(&json!("auto"), tasks, cpus, memory, MODEL_MIB);
                    assert!((1..=4).contains(&n));
                    assert!(n <= tasks.max(1) && n <= cpus.saturating_sub(1).max(1));
                    if let Some(m) = r["memory_limit"].as_u64() {
                        assert!(n <= m as usize);
                    }
                }
            }
        }
        assert_eq!(resolve(&json!(14), 2, 1, Some(0.0), MODEL_MIB).0, 2);
        assert_eq!(resolve(&json!("auto"), 8, 8, Some(2048.0), MODEL_MIB).0, 2);
        assert_eq!(resolve(&json!("auto"), 8, 8, None, MODEL_MIB).0, 4);
    }
}
