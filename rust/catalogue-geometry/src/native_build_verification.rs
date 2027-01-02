//! Scheduling only. Keep path selection and digest encoding in native_build_noop.
use super::*;
use std::io::Seek;

pub(super) fn workers(r: &Request) -> usize {
    r.jobs
        .as_ref()
        .map_or_else(|| r.workers.clamp(1, 4), jobs::verification)
}

impl Walker<'_> {
    // Only wide directories fan out. Keep at most one group per worker
    // in flight and replay its exact schema-4 bytes in sorted path order.
    pub(super) fn parallel(
        &mut self,
        root: &Path,
        path: &Path,
        entries: &[std::ffi::OsString],
        workers: usize,
        out: &mut dyn Write,
    ) -> Result<(), String> {
        const GROUP: usize = 128;
        let links = self.links;
        for batch in entries.chunks(GROUP * workers) {
            std::thread::scope(|scope| {
                let mut handles = Vec::new();
                for group in batch.chunks(GROUP) {
                    let handle = std::thread::Builder::new()
                        .spawn_scoped(scope, move || {
                            let mut walker = Walker::new(links);
                            let mut bytes = tempfile::spooled_tempfile(256 * 1024);
                            for entry in group {
                                walker.tree(root, &path.join(entry), 1, &mut bytes)?;
                            }
                            Ok::<_, String>((bytes, walker.stats))
                        })
                        .map_err(|e| e.to_string())?;
                    handles.push(handle);
                }
                for handle in handles {
                    let (mut bytes, stats) = handle
                        .join()
                        .map_err(|_| "verification worker panicked")??;
                    bytes
                        .rewind()
                        .and_then(|_| std::io::copy(&mut bytes, out))
                        .map_err(|e| e.to_string())?;
                    self.stats.hits += stats.hits;
                    self.stats.bypasses += stats.bypasses;
                    self.stats.walk += stats.walk;
                    self.stats.files += stats.files;
                }
                Ok::<_, String>(())
            })?;
        }
        Ok(())
    }
}
