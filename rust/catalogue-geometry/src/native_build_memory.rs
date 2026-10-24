//! Linux process readings, separate from estimated retained-store accounting.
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
pub(super) fn status() -> String {
    std::fs::read_to_string("/proc/self/status")
        .map(|s| parse(&s))
        .unwrap_or_else(|_| "process memory unavailable".into())
}
/// A small, always-on set of checkpoints also works with per-river tracing disabled.
/// A missing completion line identifies the phase interrupted by an external kill.
pub(super) struct Phase {
    name: &'static str,
    started: std::time::Instant,
}
impl Phase {
    pub(super) fn start(name: &'static str) -> Self {
        eprintln!("Rust: finalization {name} started; {}", status());
        Self {
            name,
            started: std::time::Instant::now(),
        }
    }
    pub(super) fn complete(self) {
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
