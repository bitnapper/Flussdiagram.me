//! Whole-build reuse before importing the PBF. Hashes are streamed, never OSM trees.
use super::*;
use std::io::Write;
#[path = "native_build_verification.rs"]
mod verification;
#[cfg(unix)]
use std::os::unix::fs::MetadataExt;
use std::time::Duration;

const RECEIPT: &str = ".native-noop-state.json";

fn content_plan(plan: &Value) -> Result<Value, String> {
    let mut plan = plan.clone();
    let fields = plan.as_object_mut().ok_or("invalid build plan")?;
    for key in ["incremental", "workers", "jobs", "batch_size"] {
        fields.remove(key);
    }
    // This limits retained intermediate data, not the generated content. In
    // auto mode it changes with available host memory between identical runs.
    // Keep file_limit_bytes: it also constrains which cached files are valid.
    fields.remove("retained_limit_bytes");
    Ok(plan)
}

pub(super) fn input(r: &Request, plan: &Value) -> Result<Value, String> {
    let plan = content_plan(plan)?;
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes, &r.svg_request))
        .transpose()?
        .map(|w| cache::hash(&w.signature));
    // Keep only small digests in the receipt. Hash every core field, including
    // future additions, without reading the PBF a second time for diagnostics.
    let mut core = cache::signature_document(r, &cache::input_digests(r)?)?;
    let fields = core.as_object_mut().unwrap();
    let mut parts = json!({"plan":cache::hash(&plan), "website":web});
    for key in ["inputs", "worker", "osmium", "libraries"] {
        parts[key] = json!(cache::hash(&fields.remove(key).unwrap()));
    }
    parts["model"] = json!(cache::hash(&core));
    Ok(parts)
}

fn changed(previous: &Value, current: &Value) -> String {
    let keys: Vec<_> = [
        "inputs",
        "worker",
        "osmium",
        "libraries",
        "model",
        "plan",
        "website",
    ]
    .into_iter()
    .filter(|key| previous[*key] != current[*key])
    .collect();
    if keys.is_empty() {
        "invalid receipt".into()
    } else {
        keys.join(", ")
    }
}

#[cfg(unix)]
type LinkKey = (u64, u64, u64, i64, i64, i64, i64);
#[cfg(unix)]
type SharedDigest = Arc<std::sync::OnceLock<Result<String, String>>>;

struct Links {
    #[cfg(unix)]
    files: std::sync::Mutex<std::collections::HashMap<LinkKey, SharedDigest>>,
    #[cfg(unix)]
    limit: usize,
}

impl Default for Links {
    fn default() -> Self {
        Self {
            #[cfg(unix)]
            files: Default::default(),
            // Room for the compressed D-A-CH build without preallocating.
            #[cfg(unix)]
            limit: 196_608,
        }
    }
}

#[cfg(unix)]
impl Links {
    fn cell(&self, key: LinkKey) -> Result<Option<SharedDigest>, String> {
        let mut files = self.files.lock().map_err(|_| "hardlink cache poisoned")?;
        // The working trees precede site/. Evicting their entries on misses
        // could discard every digest just before its second use.
        if files.len() >= self.limit {
            return Ok(files.get(&key).cloned());
        }
        Ok(Some(files.entry(key).or_default().clone()))
    }
}

#[derive(Default)]
struct Stats {
    hits: usize,
    bypasses: usize,
    walk: Duration,
    files: Duration,
}

// On 64-bit Unix the length, tag and 22 bytes fit in the space of one
// OsString. Keep short names in the sortable array without a heap allocation
// per retained name. Compare native strings, never enum tags or lossy text.
enum Name {
    #[cfg(unix)]
    Inline {
        len: u8,
        bytes: [u8; 22],
    },
    Owned(Box<std::ffi::OsStr>),
}

impl From<std::ffi::OsString> for Name {
    fn from(name: std::ffi::OsString) -> Self {
        #[cfg(unix)]
        {
            use std::os::unix::ffi::OsStrExt;
            let mut bytes = [0; 22];
            if name.len() <= bytes.len() {
                bytes[..name.len()].copy_from_slice(name.as_bytes());
                return Self::Inline {
                    len: name.len() as u8,
                    bytes,
                };
            }
        }
        Self::Owned(name.into_boxed_os_str())
    }
}

impl Name {
    fn as_os_str(&self) -> &std::ffi::OsStr {
        match self {
            #[cfg(unix)]
            Self::Inline { len, bytes } => {
                use std::os::unix::ffi::OsStrExt;
                std::ffi::OsStr::from_bytes(&bytes[..usize::from(*len)])
            }
            Self::Owned(name) => name,
        }
    }
}

struct Walker<'a> {
    links: &'a Links,
    buffer: Vec<u8>,
    stats: Stats,
}

impl<'a> Walker<'a> {
    fn new(links: &'a Links) -> Self {
        Self {
            links,
            buffer: vec![0; 64 * 1024],
            stats: Stats::default(),
        }
    }

    fn file(&mut self, path: &Path, _metadata: &fs::Metadata) -> Result<String, String> {
        #[cfg(unix)]
        if _metadata.nlink() > 1 {
            let m = _metadata;
            let key = (
                m.dev(),
                m.ino(),
                m.size(),
                m.mtime(),
                m.mtime_nsec(),
                m.ctime(),
                m.ctime_nsec(),
            );
            // Only the lookup holds the map lock. Concurrent aliases wait for
            // this inode alone, and share read errors as well as successful hashes.
            let Some(cell) = self.links.cell(key)? else {
                self.stats.bypasses += 1;
                return cache::digest_buffered(path, &mut self.buffer);
            };
            let mut hit = true;
            let result = cell.get_or_init(|| {
                hit = false;
                cache::digest_buffered(path, &mut self.buffer)
            });
            self.stats.hits += usize::from(hit);
            return result.clone();
        }
        cache::digest_buffered(path, &mut self.buffer)
    }

    fn tree(
        &mut self,
        root: &Path,
        path: &Path,
        workers: usize,
        out: &mut dyn Write,
    ) -> Result<(), String> {
        let start = Instant::now();
        let metadata = fs::symlink_metadata(path).map_err(|e| e.to_string())?;
        let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
        if relative.parent() == Some(Path::new("site"))
            && cache::external_catchment(relative.file_name().unwrap())
        {
            return Ok(());
        }
        let name = relative.to_string_lossy();
        out.write_all(&(name.len() as u64).to_le_bytes())
            .and_then(|_| out.write_all(name.as_bytes()))
            .map_err(|e| e.to_string())?;
        if metadata.is_dir() {
            out.write_all(b"directory").map_err(|e| e.to_string())?;
            let mut entries = fs::read_dir(path)
                .map_err(|e| e.to_string())?
                .map(|entry| entry.map(|e| Name::from(e.file_name())))
                .collect::<Result<Vec<_>, _>>()
                .map_err(|e| e.to_string())?;
            entries.sort_unstable_by(|a, b| a.as_os_str().cmp(b.as_os_str()));
            self.stats.walk += start.elapsed();
            if workers > 1 && entries.len() >= 256 {
                self.parallel(root, path, &entries, workers, out)?;
            } else {
                for entry in entries {
                    self.tree(root, &path.join(entry.as_os_str()), workers, out)?;
                }
            }
        } else if metadata.file_type().is_file() {
            self.stats.walk += start.elapsed();
            let reading = Instant::now();
            let digest = self.file(path, &metadata)?;
            self.stats.files += reading.elapsed();
            out.write_all(b"file")
                .and_then(|_| out.write_all(digest.as_bytes()))
                .map_err(|e| e.to_string())?;
        } else {
            return Err("non-ordinary file in native snapshot".into());
        }
        Ok(())
    }
}

fn outputs(r: &Request) -> Result<(String, Stats, usize), String> {
    let workers = verification::workers(r);
    let links = Links::default();
    let mut walker = Walker::new(&links);
    let mut hash = Sha256::new();
    for (name, _) in publication::styles(r) {
        walker.tree(
            &r.output_path,
            &r.output_path.join(name),
            workers,
            &mut hash,
        )?;
    }
    for name in [".native-build.json", "rivers", "waterbodies", "site"] {
        let path = r.output_path.join(name);
        if path.try_exists().map_err(|e| e.to_string())? {
            walker.tree(&r.output_path, &path, workers, &mut hash)?;
        }
    }
    Ok((format!("{:x}", hash.finalize()), walker.stats, workers))
}

pub(super) fn review_digest(r: &Request) -> Result<Value, String> {
    match &r.review {
        Some(review) if review.state_path.try_exists().map_err(|e| e.to_string())? => {
            Ok(json!(cache::digest(&review.state_path)?))
        }
        _ => Ok(Value::Null),
    }
}

fn reusable_report(report: &Value) -> bool {
    report["completed"] == true
        && report["schema_version"] == 127
        && report["rivers"].as_array().is_some_and(|rows| {
            rows.iter().all(|r| {
                matches!(
                    r["status"].as_str(),
                    Some("ok" | "error" | "deferred" | "review_required")
                )
            })
        })
}

pub(super) fn save(
    r: &Request,
    plan: &Value,
    model_review: &Value,
    before: &Value,
    report_digest: &str,
) -> Result<(), String> {
    let after = input(r, plan)?;
    if &after != before {
        return Err("build inputs changed during processing".into());
    }
    let review = review_digest(r)?;
    // The model process records this while holding the review lock, including
    // legitimate first-time baselines. External edits must not be blessed here.
    if &review != model_review {
        return Err("review state changed since model processing".into());
    }
    let value = json!({"schema":4,"input":after,"review":review,"outputs":outputs(r)?.0,
        "report":report_digest});
    write_receipt(r, &value)
}

fn write_receipt(r: &Request, value: &Value) -> Result<(), String> {
    let mut temp = tempfile::NamedTempFile::new_in(&r.output_path).map_err(|e| e.to_string())?;
    serde_json::to_writer(temp.as_file_mut(), &value).map_err(|e| e.to_string())?;
    temp.persist(r.output_path.join(RECEIPT))
        .map_err(|e| e.to_string())?;
    Ok(())
}

pub(super) fn update_report(
    r: &Request,
    mut receipt: Value,
    report_digest: &str,
) -> Result<(), String> {
    receipt["report"] = json!(report_digest);
    write_receipt(r, &receipt)
}

pub(super) fn reuse(
    r: &Request,
    input: &Value,
    cli: Option<bool>,
) -> Option<(report::Report, Value)> {
    if !r.incremental {
        return None;
    }
    let started = Instant::now();
    let path = r.output_path.join(RECEIPT);
    let metadata = fs::symlink_metadata(&path)
        .map_err(|e| {
            eprintln!("Rust: whole-build reuse unavailable: cannot access receipt: {e}");
        })
        .ok()?;
    if !metadata.file_type().is_file() || metadata.len() > 4096 {
        eprintln!("Rust: whole-build reuse unavailable: invalid receipt file");
        return None;
    }
    let receipt: Value = fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .or_else(|| {
            eprintln!("Rust: whole-build reuse unavailable: unreadable or malformed receipt");
            None
        })?;
    if receipt["schema"] != 4 {
        eprintln!("Rust: whole-build reuse unavailable: receipt version changed");
        return None;
    }
    if &receipt["input"] != input {
        eprintln!(
            "Rust: whole-build reuse unavailable: build inputs changed ({})",
            changed(&receipt["input"], input)
        );
        return None;
    }
    if !review_digest(r).is_ok_and(|digest| receipt["review"] == digest) {
        eprintln!("Rust: whole-build reuse unavailable: review state changed or unreadable");
        return None;
    }
    eprintln!("Rust: unchanged inputs; verifying native output files before PBF import");
    let check = Instant::now();
    let Some((_, stats, workers)) = outputs(r)
        .ok()
        .filter(|(digest, _, _)| receipt["outputs"] == *digest)
    else {
        eprintln!("Rust: whole-build reuse unavailable: output files changed or unreadable");
        return None;
    };
    let output_time = check.elapsed();
    let reading = Instant::now();
    let report_path = r.output_path.join("build-report.json");
    let mut streamed = report::Report::read(
        &report_path,
        receipt["report"].as_str().unwrap_or_default(),
        cli,
        true,
    )
    .map_err(|e| eprintln!("Rust: whole-build reuse unavailable: build report: {e}"))
    .ok()?;
    if cli == Some(true) {
        eprintln!(
            "Rust: verification outputs={:.3}s workers={workers} hardlink_hits={} hardlink_bypasses={} walk_sum={:.3}s file_sum={:.3}s report_read={:.3}s",
            output_time.as_secs_f64(), stats.hits, stats.bypasses, stats.walk.as_secs_f64(), stats.files.as_secs_f64(),
            reading.elapsed().as_secs_f64()
        );
    }
    let report = &mut streamed.fields;
    if !reusable_report(report) {
        eprintln!("Rust: whole-build reuse unavailable: incompatible or incomplete report");
        return None;
    }
    let count = streamed.successful;
    let errors = streamed.errors;
    if errors > 0 && std::env::var("FLUSSDIAGRAMME_NATIVE_RETRY_ERRORS").as_deref() == Ok("1") {
        eprintln!("Rust: retrying {errors} known river errors; successful river checkpoints remain eligible");
        return None;
    }
    report["cache"] = json!({"incremental":true,"reused":count,"rebuilt":0,"whole_build_reused":true,
            "known_errors_reused":errors});
    if report.get("cleanup").is_some() {
        report["cleanup"] = json!({"removed":0,"freed_bytes":0,"skipped":0});
    }
    report["batches"] = json!([]);
    report["live_timings"] = json!({});
    report["timings"] = json!({"import_seconds":0.0,"index_seconds":0.0,
        "structural_qa_seconds":0.0,"area_index_seconds":0.0,"finalization_import_seconds":0.0,
        "total_seconds":started.elapsed().as_secs_f64()});
    report["processes"] = json!({"supervisor":std::process::id()});
    for key in ["waterbodies", "publication"] {
        if report[key]["enabled"] == true {
            report[key]["cache_status"] = json!("reused");
            report[key]["phase_seconds"] = json!({});
            let estimate = if key == "waterbodies" {
                "plan_estimated_bytes"
            } else {
                "estimated_plan_bytes"
            };
            report[key][estimate] = json!(0);
        }
    }
    eprintln!("Rust: unchanged build reused; no PBF import or rendering ({count} successful rivers, {errors} known errors; review statuses preserved)");
    Some((streamed, receipt))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn identifies_all_changed_components() {
        let before = json!({"worker":"a","inputs":"a","plan":"same","osmium":"a"});
        let after = json!({"worker":"b","inputs":"b","plan":"same","osmium":"b"});
        assert_eq!(changed(&before, &after), "inputs, worker, osmium");
    }
    #[test]
    fn scheduling_and_memory_budget_do_not_change_content_identity() {
        let plan = json!({"incremental":false,"retained_limit_bytes":18681u64 * 1024 * 1024,
            "file_limit_bytes":1024,"svg_request":{"stylesheet":"css"},
            "selection":{"all":true},"future_option":true});
        let expected = content_plan(&plan).unwrap();
        let mut changed = plan.clone();
        changed["incremental"] = json!(true);
        changed["workers"] = json!(2);
        changed["jobs"] = json!("auto");
        changed["batch_size"] = json!(8);
        for mib in [17432u64, 20000] {
            changed["retained_limit_bytes"] = json!(mib * 1024 * 1024);
            assert_eq!(content_plan(&changed).unwrap(), expected);
        }
        for key in [
            "file_limit_bytes",
            "svg_request",
            "selection",
            "future_option",
        ] {
            let mut changed = plan.clone();
            changed[key] = Value::Null;
            assert_ne!(content_plan(&changed).unwrap(), expected, "{key}");
        }
        assert!(content_plan(&Value::Null).is_err());
    }
    #[test]
    fn completed_mixed_results_are_reusable_but_incomplete_or_unknown_are_not() {
        let mut report = json!({"completed":true,"schema_version":127,"rivers":[
            {"status":"ok"},{"status":"error"},{"status":"deferred"},{"status":"review_required"}]});
        assert!(reusable_report(&report));
        report["completed"] = json!(false);
        assert!(!reusable_report(&report));
        report["completed"] = json!(true);
        report["rivers"][0]["status"] = json!("pending");
        assert!(!reusable_report(&report));
    }
    fn fingerprint(root: &Path) -> String {
        let links = Links::default();
        let mut snapshot = Walker::new(&links);
        let mut hash = Sha256::new();
        snapshot
            .tree(root, &root.join("site"), 1, &mut hash)
            .unwrap();
        format!("{:x}", hash.finalize())
    }
    #[test]
    #[cfg(unix)]
    fn mixed_name_storage_preserves_native_order_and_snapshot_bytes() {
        use std::os::unix::ffi::OsStringExt;
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        let mut names: Vec<_> = (0..270)
            .map(|i| std::ffi::OsString::from(format!("W{i}.html")))
            .collect();
        for len in [21, 22, 23, 100] {
            names.push(std::ffi::OsString::from("A".repeat(len)));
            // Some Unix filesystems reject invalid UTF-8 before read_dir.
            let raw = std::ffi::OsString::from_vec(vec![0xff; len]);
            assert_eq!(Name::from(raw.clone()).as_os_str(), raw);
        }
        names.push("Mühle".into());
        names.sort_unstable();
        let links = Links::default();
        let mut reference = Walker::new(&links);
        let mut expected = Vec::new();
        expected.extend_from_slice(&4u64.to_le_bytes());
        expected.extend_from_slice(b"sitedirectory");
        for (i, name) in names.iter().enumerate() {
            let path = site.join(name);
            fs::write(&path, i.to_string()).unwrap();
            reference.tree(root, &path, 1, &mut expected).unwrap();
        }
        for workers in [1, 2, 4] {
            let mut actual = Vec::new();
            Walker::new(&links)
                .tree(root, &site, workers, &mut actual)
                .unwrap();
            assert_eq!(actual, expected);
        }
    }

    #[test]
    #[cfg(unix)]
    fn parallel_groups_match_serial_order_and_reject_symlinks() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        for i in (0..523).rev() {
            let folder = site.join(format!("{i:04}"));
            fs::create_dir(&folder).unwrap();
            fs::write(folder.join("data"), i.to_string()).unwrap();
        }
        fs::hard_link(site.join("0000/data"), site.join("0150/link")).unwrap();
        fs::hard_link(site.join("0000/data"), site.join("0522/link")).unwrap();
        let expected = fingerprint(root);
        for workers in [2, 4] {
            let links = Links::default();
            let mut walker = Walker::new(&links);
            let mut hash = Sha256::new();
            walker.tree(root, &site, workers, &mut hash).unwrap();
            assert_eq!(walker.stats.hits, 2);
            assert_eq!(format!("{:x}", hash.finalize()), expected);
        }
        std::os::unix::fs::symlink(site.join("0000/data"), site.join("0400/bad")).unwrap();
        assert!(Walker::new(&Links::default())
            .tree(root, &site, 4, &mut Sha256::new())
            .is_err());
    }

    #[test]
    #[cfg(unix)]
    fn full_cache_keeps_hits_and_hashes_every_uncached_path() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        for i in 0..150 {
            let path = site.join(format!("a{i:03}"));
            fs::write(&path, i.to_string()).unwrap();
            fs::hard_link(&path, site.join(format!("b{i:03}"))).unwrap();
        }
        let expected = fingerprint(root);
        for workers in [1, 4] {
            let links = Links {
                limit: 1,
                ..Links::default()
            };
            let mut walker = Walker::new(&links);
            let mut hash = Sha256::new();
            walker.tree(root, &site, workers, &mut hash).unwrap();
            assert_eq!(links.files.lock().unwrap().len(), 1);
            assert_eq!(walker.stats.hits, 1);
            assert_eq!(walker.stats.bypasses, 298);
            assert_eq!(format!("{:x}", hash.finalize()), expected);
        }

        let links = Links {
            limit: 0,
            ..Links::default()
        };
        let mut walker = Walker::new(&links);
        let path = site.join("a001");
        let before = walker.file(&path, &fs::metadata(&path).unwrap()).unwrap();
        fs::write(&path, "x").unwrap();
        let metadata = fs::metadata(&path).unwrap();
        assert_ne!(walker.file(&path, &metadata).unwrap(), before);
        fs::remove_file(&path).unwrap();
        assert!(walker.file(&path, &metadata).is_err());
    }

    #[test]
    fn detects_same_size_edits_additions_and_deletions() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        fs::create_dir(root.join("site")).unwrap();
        fs::write(root.join("site/a"), "old").unwrap();
        let original = fingerprint(root);
        fs::write(root.join("site/a"), "new").unwrap();
        assert_ne!(original, fingerprint(root));
        fs::write(root.join("site/a"), "old").unwrap();
        assert_eq!(original, fingerprint(root));
        fs::write(root.join("site/b"), "").unwrap();
        assert_ne!(original, fingerprint(root));
        fs::remove_file(root.join("site/b")).unwrap();
        assert_eq!(original, fingerprint(root));
        fs::remove_file(root.join("site/a")).unwrap();
        assert_ne!(original, fingerprint(root));
    }
    #[test]
    #[cfg(unix)]
    fn hardlinks_keep_all_names_and_are_read_once_per_pass() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        let a = site.join("a");
        let b = site.join("b");
        fs::write(&a, "one").unwrap();
        fs::write(&b, "one").unwrap();
        let expected = fingerprint(root);
        fs::remove_file(&b).unwrap();
        fs::hard_link(&a, &b).unwrap();
        let links = Links::default();
        let mut snapshot = Walker::new(&links);
        let mut hash = Sha256::new();
        snapshot.tree(root, &site, 1, &mut hash).unwrap();
        assert_eq!(snapshot.stats.hits, 1);
        assert_eq!(format!("{:x}", hash.finalize()), expected);
        fs::write(&a, "two").unwrap();
        assert_ne!(fingerprint(root), expected);
        let links = Links::default();
        let mut snapshot = Walker::new(&links);
        let mut hash = Sha256::new();
        snapshot.tree(root, &a, 1, &mut hash).unwrap();
        fs::write(&b, "longer").unwrap();
        snapshot.tree(root, &b, 1, &mut hash).unwrap();
        assert_eq!(snapshot.stats.hits, 0);
    }
    #[test]
    fn catchment_helper_does_not_invalidate_native_snapshot() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        fs::create_dir(root.join("site")).unwrap();
        let original = fingerprint(root);
        fs::write(root.join("site/catchments-index.json"), "{}").unwrap();
        fs::create_dir(root.join("site/catchments")).unwrap();
        fs::write(root.join("site/catchments/a.geojson"), "{}").unwrap();
        assert_eq!(original, fingerprint(root));
    }
}
