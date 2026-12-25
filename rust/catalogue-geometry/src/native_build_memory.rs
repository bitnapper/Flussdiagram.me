//! Process readings, separate from estimated retained-store accounting.
#[cfg(target_os = "macos")]
pub(crate) fn resident_kib() -> Option<(u64, u64)> {
    use mach2::{kern_return::KERN_SUCCESS, task::task_info, task_info::*, traps::mach_task_self};
    let mut info = std::mem::MaybeUninit::<mach_task_basic_info>::uninit();
    let mut count = MACH_TASK_BASIC_INFO_COUNT;
    // SAFETY: the flavor, buffer and word count match. Only read a full result.
    unsafe {
        let result = task_info(
            mach_task_self(),
            MACH_TASK_BASIC_INFO,
            info.as_mut_ptr().cast(),
            &mut count,
        );
        if result != KERN_SUCCESS || count != MACH_TASK_BASIC_INFO_COUNT {
            return None;
        }
        let info = info.assume_init();
        Some((info.resident_size / 1024, info.resident_size_max / 1024))
    }
}

#[cfg(target_os = "macos")]
pub(super) fn status() -> String {
    resident_kib()
        .map(|(rss, peak)| {
            format!(
                "Rust process: rss={:.1} MiB, peak_rss={:.1} MiB",
                rss as f64 / 1024.,
                peak as f64 / 1024.
            )
        })
        .unwrap_or_else(|| "process memory unavailable".into())
}

#[cfg(any(test, not(target_os = "macos")))]
fn parse(status: &str) -> String {
    let mut result = Vec::new();
    for (field, label) in [
        ("VmRSS:", "rss"),
        ("VmHWM:", "peak_rss"),
        ("VmSwap:", "swap"),
    ] {
        if let Some(value) = status.lines().find_map(|line| {
            let mut parts = line.split_whitespace();
            if parts.next()? != field {
                return None;
            }
            let kib = parts.next()?.parse::<u64>().ok()?;
            (parts.next()? == "kB").then_some(kib)
        }) {
            result.push(format!("{label}={:.1} MiB", value as f64 / 1024.));
        }
    }
    if result.is_empty() {
        "process memory unavailable".into()
    } else {
        format!("Rust process: {}", result.join(", "))
    }
}
#[cfg(not(target_os = "macos"))]
pub(super) fn status() -> String {
    std::fs::read_to_string("/proc/self/status")
        .map(|s| parse(&s))
        .unwrap_or_else(|_| "process memory unavailable".into())
}
/// A small, always-on set of checkpoints also works with per-river tracing disabled.
/// A missing completion line identifies the phase interrupted by an external kill.
pub(crate) struct Phase {
    name: &'static str,
    started: std::time::Instant,
}
impl Phase {
    pub(crate) fn start(name: &'static str) -> Self {
        eprintln!("Rust: finalization {name} started; {}", status());
        Self {
            name,
            started: std::time::Instant::now(),
        }
    }
    pub(crate) fn complete(self) {
        eprintln!(
            "Rust: finalization {} completed in {:.3}s; {}",
            self.name,
            self.started.elapsed().as_secs_f64(),
            status()
        );
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(target_os = "macos")]
    #[test]
    fn reads_current_and_peak_resident_memory() {
        let (rss, peak) = resident_kib().unwrap();
        assert!(rss > 0 && peak >= rss);
        assert!(status().contains("peak_rss="));
    }
    #[test]
    fn reports_process_values_in_mib_without_counting_virtual_size() {
        assert_eq!(
            parse("VmSize: 999999999 kB\nVmRSS: 2048 kB\nVmHWM: 4096 kB\nVmSwap: 1024 kB\n"),
            "Rust process: rss=2.0 MiB, peak_rss=4.0 MiB, swap=1.0 MiB"
        );
        assert_eq!(
            parse("VmRSS: broken kB\nVmSwap: 1 MB"),
            "process memory unavailable"
        );
    }
}

// macOS malloc/malloc.h. A null zone selects all allocator zones.
#[cfg(target_os = "macos")]
#[repr(C)]
#[derive(Default)]
struct MallocStatistics {
    blocks_in_use: u32,
    size_in_use: usize,
    max_size_in_use: usize,
    size_allocated: usize,
}

#[cfg(target_os = "macos")]
unsafe extern "C" {
    fn malloc_zone_statistics(zone: *mut std::ffi::c_void, stats: *mut MallocStatistics);
}

#[cfg(target_os = "macos")]
pub(crate) fn heap_bytes() -> (usize, usize) {
    let mut stats = MallocStatistics::default();
    // SAFETY: the C-compatible statistics buffer is writable for the call.
    unsafe {
        malloc_zone_statistics(std::ptr::null_mut(), &mut stats);
    }
    (stats.size_in_use, stats.size_allocated)
}

/// Only call after dropping large temporary structures, never per river.
pub(super) fn release_unused(_after: &'static str) {
    #[cfg(target_os = "macos")]
    {
        unsafe extern "C" {
            fn malloc_zone_pressure_relief(zone: *mut std::ffi::c_void, goal: usize) -> usize;
        }
        let enabled = match std::env::var("FLUSSDIAGRAMME_RELEASE_UNUSED").as_deref() {
            Ok("1") => true,
            Ok("0") => false,
            _ => return,
        };
        let (live, allocated) = heap_bytes();
        let before = status();
        let start = std::time::Instant::now();
        let released = if enabled {
            // SAFETY: malloc/malloc.h specifies NULL for all zones and zero
            // for best-effort reclamation of all unused pages.
            unsafe { malloc_zone_pressure_relief(std::ptr::null_mut(), 0) }
        } else {
            0
        };
        let mib = |bytes: usize| bytes as f64 / 1048576.;
        eprintln!(
            "Rust: allocator after {_after} enabled={enabled} live={:.1} MiB allocated={:.1} MiB released={:.1} MiB in {:.3}s; before {before}; after {}",
            mib(live), mib(allocated), mib(released), start.elapsed().as_secs_f64(), status()
        );
    }
}
