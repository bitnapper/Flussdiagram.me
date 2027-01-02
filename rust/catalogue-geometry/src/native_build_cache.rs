//! Content-bound checkpoints and recoverable directory replacement for the direct build.
use super::*;
use serde::{Deserialize, Serialize};
use std::io::Write;

pub(super) const STATE: &str = ".native-build-state.json";
const OWNER: &str = ".native-build.json";
const LOCK: &str = ".native-build.lock";
const BACKUPS: &str = ".native-build-backups";

// Reserved top-level site additions owned by the separate GKZ helper.
// Callers must restrict this predicate to the site root; catchments.js is native.
pub(super) fn external_catchment(name: &std::ffi::OsStr) -> bool {
    let name = name.to_string_lossy();
    name == "catchments" || name.starts_with("catchments-")
}

pub(super) fn successful_files(rows: &[Value]) -> BTreeMap<String, &Value> {
    rows.iter()
        .filter(|v| v["status"] == "ok")
        .map(|v| (v["river_id"].as_str().unwrap().to_owned(), &v["files"]))
        .collect()
}

pub(super) fn digest(path: &Path) -> Result<String, String> {
    digest_buffered(path, &mut [0; 64 * 1024])
}

pub(super) fn digest_buffered(path: &Path, buffer: &mut [u8]) -> Result<String, String> {
    let mut file = fs::File::open(path).map_err(|e| e.to_string())?;
    let mut hash = Sha256::new();
    loop {
        let n = file.read(buffer).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        hash.update(&buffer[..n]);
    }
    Ok(format!("{:x}", hash.finalize()))
}
pub(super) fn runtime_identity() -> Result<Value, String> {
    let executable = std::env::current_exe().map_err(|e| e.to_string())?;
    // Hash the executing inode on Linux, even when its pathname was replaced.
    #[cfg(target_os = "linux")]
    let source = Path::new("/proc/self/exe");
    #[cfg(not(target_os = "linux"))]
    let source = executable.as_path();
    Ok(json!({"executable":executable,"sha256":digest(source)?,
        "package_version":env!("CARGO_PKG_VERSION"),"feature_trace_schema":1}))
}
pub(super) fn hash(value: &Value) -> String {
    format!("{:x}", Sha256::digest(serde_json::to_vec(value).unwrap()))
}
fn executable(command: &str) -> Result<PathBuf, String> {
    let path = PathBuf::from(command);
    if path.is_absolute() || path.components().count() > 1 {
        return Ok(path);
    }
    std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default())
        .map(|p| p.join(command))
        .find(|p| p.is_file())
        .ok_or("osmium command not found".into())
}
pub(super) fn input_digests(r: &Request) -> Result<Vec<String>, String> {
    r.paths.iter().map(|p| digest(Path::new(p))).collect()
}

pub(super) fn signature_document(r: &Request, inputs: &[String]) -> Result<Value, String> {
    let mut libraries = BTreeMap::new();
    for library in [
        &r.model_configuration["features"]["geos_library"],
        &r.model_configuration["start"]["geodesic_runtime"]["library"],
    ] {
        let path = Path::new(library.as_str().ok_or("missing native runtime path")?);
        libraries.insert(path.to_path_buf(), digest(path)?);
        if let Some(parent) = path.parent() {
            for entry in fs::read_dir(parent).map_err(|e| e.to_string())? {
                let entry = entry.map_err(|e| e.to_string())?;
                let name = entry.file_name();
                let name = name.to_string_lossy();
                if (name.starts_with("libgeos") || name.starts_with("libproj"))
                    && entry.path().is_file()
                {
                    libraries.insert(entry.path(), digest(&entry.path())?);
                }
            }
        }
    }
    Ok(json!({"cache_schema":1,"inputs":inputs,"filters":r.filters,
        "casefold":r.casefold,"whitespace":r.whitespace,"model":r.model_configuration,
        "svg":r.svg_request,"browser":r.browser(),"shared_styles":r.website.is_some(),"areas":r.areas,"libraries":libraries,
        "worker":env!("WORKER_CONTENT_SHA256"),
        "osmium":digest(&executable(&r.osmium_command)?)?}))
}

pub(super) fn signature(r: &Request) -> Result<String, String> {
    signature_with_inputs(r, &input_digests(r)?)
}

pub(super) fn signature_with_inputs(r: &Request, inputs: &[String]) -> Result<String, String> {
    Ok(hash(&signature_document(r, inputs)?))
}

// Stream a large field in its original sorted JSON position.
pub(super) struct ReplaceField<'a, T>(pub(super) &'a Value, pub(super) &'static str, pub(super) T);
impl<T: Serialize> Serialize for ReplaceField<'_, T> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::{Error, SerializeMap};
        let fields = self
            .0
            .as_object()
            .filter(|o| o.contains_key(self.1))
            .ok_or_else(|| S::Error::custom("missing signature field"))?;
        let mut map = serializer.serialize_map(Some(fields.len()))?;
        for (key, value) in fields {
            if key == self.1 {
                map.serialize_entry(key, &self.2)?;
            } else {
                map.serialize_entry(key, value)?;
            }
        }
        map.end()
    }
}
struct LinkRows<'a>(&'a crate::raw::WayLinks);
impl Serialize for LinkRows<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        #[derive(Serialize)]
        struct Row<'a> {
            river_id: &'a str,
            way_id: i64,
        }
        serializer.collect_seq(self.0.iter().map(|(way_id, river_id)| Row {
            river_id,
            way_id: *way_id,
        }))
    }
}

pub(super) fn signatures(
    r: &Request,
    inputs: &[String],
    links: &links::Links,
) -> Result<(String, String), String> {
    let mut document = signature_document(r, inputs)?;
    let model = &document["model"];
    let finalize = ReplaceField(&model["finalize"], "way_river_ids", LinkRows(&links.0));
    let full = ReplaceField(
        &document,
        "model",
        ReplaceField(model, "finalize", finalize),
    );
    let mut digest = Sha256::new();
    serde_json::to_writer(&mut digest, &full).map_err(|e| e.to_string())?;
    let global = format!("{:x}", digest.finalize());
    document.as_object_mut().unwrap().remove("inputs");
    document["model"]["finalize"]["way_river_ids"] = json!([]);
    Ok((global, hash(&document)))
}
pub(super) fn directory(path: &Path) -> Result<(), String> {
    let kind = fs::symlink_metadata(path)
        .map_err(|e| e.to_string())?
        .file_type();
    if !kind.is_dir() || kind.is_symlink() {
        return Err("native cache requires an ordinary directory".into());
    }
    Ok(())
}
pub(super) fn initialize(path: &Path, existing: bool) -> Result<fs::File, String> {
    directory(path)?;
    let owner = json!({"schema_version":1,"kind":"native-river-build"});
    if existing {
        let p = path.join(OWNER);
        if fs::symlink_metadata(&p)
            .map_err(|e| e.to_string())?
            .file_type()
            .is_symlink()
        {
            return Err("invalid native output ownership".into());
        }
        let mut bytes = Vec::new();
        fs::File::open(p)
            .map_err(|e| e.to_string())?
            .take(4097)
            .read_to_end(&mut bytes)
            .map_err(|e| e.to_string())?;
        if serde_json::from_slice::<Value>(&bytes).ok() != Some(owner.clone()) {
            return Err("incremental output requires native build ownership".into());
        }
    } else {
        crate::artifact_json::write(&path.join(OWNER), &owner.to_string())?;
    }
    let lock = path.join(LOCK);
    if fs::symlink_metadata(&lock).is_ok_and(|m| m.file_type().is_symlink()) {
        return Err("native build lock must not be a symlink".into());
    }
    let file = fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(lock)
        .map_err(|e| e.to_string())?;
    file.try_lock()
        .map_err(|e| format!("native output is locked: {e:?}"))?;
    Ok(file)
}
pub(super) fn recover(root: &Path) -> Result<(), String> {
    directory(&root.join("rivers"))?;
    let backups = root.join(BACKUPS);
    if backups.try_exists().map_err(|e| e.to_string())? {
        directory(&backups)?;
        for entry in fs::read_dir(&backups).map_err(|e| e.to_string())? {
            let entry = entry.map_err(|e| e.to_string())?;
            let name = entry.file_name();
            let id = name.to_str().ok_or("invalid backup identity")?;
            if !identity(id) {
                return Err("invalid native backup identity".into());
            }
            directory(&entry.path())?;
            let target = root.join("rivers").join(id);
            if target.try_exists().map_err(|e| e.to_string())? {
                directory(&target)?;
                fs::remove_dir_all(entry.path()).map_err(|e| e.to_string())?;
            } else {
                fs::rename(entry.path(), target).map_err(|e| e.to_string())?;
            }
        }
        fs::remove_dir(&backups).map_err(|e| e.to_string())?;
    }
    for entry in fs::read_dir(root).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        if entry
            .file_name()
            .to_string_lossy()
            .starts_with(".flussdiagramme-build-")
        {
            directory(&entry.path())?;
            fs::remove_dir_all(entry.path()).map_err(|e| e.to_string())?;
        }
        if entry
            .file_name()
            .to_string_lossy()
            .starts_with(".native-build-report-")
        {
            if !entry.file_type().map_err(|e| e.to_string())?.is_file() {
                return Err("invalid native report temporary file".into());
            }
            fs::remove_file(entry.path()).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct State {
    schema_version: u32,
    signature: String,
    area_signature: Option<String>,
    river_id: String,
    row_sha256: String,
    row: Value,
}

pub(super) struct Hit {
    pub(super) row: Value,
    pub(super) area_current: bool,
}

pub(super) fn save(
    directory: &Path,
    signature: &str,
    area_signature: Option<&str>,
    id: &str,
    row: &Value,
) -> Result<(), String> {
    // Per-run measurements stay in the report. Cache hits reset them anyway.
    let mut row = row.clone();
    let fields = row.as_object_mut().ok_or("invalid river checkpoint row")?;
    fields.remove("phase_seconds");
    fields.remove("parallel");
    let state = State {
        schema_version: 3,
        signature: signature.into(),
        area_signature: area_signature.map(str::to_owned),
        river_id: id.into(),
        row_sha256: hash(&row),
        row,
    };
    // Area-only refreshes can replace the checkpoint in an existing river
    // directory. Publish the state atomically, just like the build report.
    let mut staged = tempfile::NamedTempFile::new_in(directory).map_err(|e| e.to_string())?;
    serde_json::to_writer(staged.as_file_mut(), &state).map_err(|e| e.to_string())?;
    staged
        .persist(directory.join(STATE))
        .map_err(|e| e.to_string())?;
    Ok(())
}

pub(super) fn reused(
    root: &Path,
    signature: &str,
    area_signature: Option<&str>,
    id: &str,
    limit: u64,
    timings: &mut timings::Timings,
) -> Option<Hit> {
    let directory = root.join("rivers").join(id);
    let state = timings.cache_check("checkpoint", || {
        state(&directory, Some(signature), id, limit)
    })?;
    timings.cache_check("artifacts", || {
        artifacts(&directory, state, area_signature, id, limit)
    })
}

fn state(directory: &Path, signature: Option<&str>, id: &str, limit: u64) -> Option<State> {
    self::directory(directory).ok()?;
    let path = directory.join(STATE);
    if !fs::symlink_metadata(&path).ok()?.file_type().is_file() {
        return None;
    }
    let mut bytes = Vec::new();
    fs::File::open(path)
        .ok()?
        .take(limit + 1)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() as u64 > limit {
        return None;
    }
    let state: State = serde_json::from_slice(&bytes).ok()?;
    if state.schema_version != 3
        || signature.is_some_and(|expected| state.signature != expected)
        || state.river_id != id
        || state.row_sha256 != hash(&state.row)
        || state.row["river_id"] != id
        || state.row["status"] != "ok"
        || !state.row["facts"].is_object()
        || !state.row["qa"].is_object()
    {
        return None;
    }
    Some(state)
}

fn artifacts(
    directory: &Path,
    state: State,
    area_signature: Option<&str>,
    id: &str,
    limit: u64,
) -> Option<Hit> {
    let expected = state.row["files"].as_array()?;
    if !matches!(expected.len(), 1 | 3) {
        return None;
    }
    let names: &[&str] = if expected.len() == 1 {
        &["river.json.gz"]
    } else {
        &["river.json", "river.geojson", "river.svg"]
    };
    for (&name, ack) in names.iter().zip(expected) {
        let path = directory.join(name);
        if !fs::symlink_metadata(&path).ok()?.file_type().is_file() {
            return None;
        }
        if file(&path, &format!("rivers/{id}/{name}"), limit)
            .ok()?
            .ne(ack)
        {
            return None;
        }
    }
    Some(Hit {
        row: state.row,
        area_current: state.area_signature.as_deref() == area_signature,
    })
}
#[path = "native_build_cleanup.rs"]
mod cleanup;
pub(super) use cleanup::prune;

pub(super) fn commit(root: &Path, staged: &Path, id: &str) -> Result<(), String> {
    let target = root.join("rivers").join(id);
    let backups = root.join(BACKUPS);
    let backup = backups.join(id);
    let existing = fs::symlink_metadata(&target).is_ok();
    if existing {
        directory(&target)?;
        if !backups.exists() {
            fs::create_dir(&backups).map_err(|e| e.to_string())?;
        }
        directory(&backups)?;
        fs::rename(&target, &backup).map_err(|e| e.to_string())?;
    }
    if let Err(error) = fs::rename(staged, &target) {
        if existing {
            fs::rename(&backup, &target).map_err(|e| format!("replacement rollback: {e}"))?;
        }
        return Err(error.to_string());
    }
    if existing {
        let _ = fs::remove_dir_all(backup);
        let _ = fs::remove_dir(backups);
    }
    Ok(())
}
pub(super) fn report(root: &Path, value: &impl Serialize) -> Result<(), String> {
    persist_report(root, |file| {
        let mut out = std::io::BufWriter::new(file);
        serde_json::to_writer(&mut out, value).map_err(|e| e.to_string())?;
        out.flush().map_err(|e| e.to_string())
    })
}

#[cfg(test)]
fn report_with_digest(root: &Path, value: &Value) -> Result<String, String> {
    report(root, value)?;
    digest(&root.join("build-report.json"))
}

pub(super) struct DigestWriter<W>(pub W, pub Sha256);
impl<W: Write> Write for DigestWriter<W> {
    fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
        let n = self.0.write(data)?;
        self.1.update(&data[..n]);
        Ok(n)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        self.0.flush()
    }
}

pub(super) struct RiverRows(std::io::BufWriter<fs::File>, bool);
impl RiverRows {
    pub(super) fn new(dir: &Path) -> Result<Self, String> {
        let file = tempfile::tempfile_in(dir).map_err(|e| e.to_string())?;
        Ok(Self(
            std::io::BufWriter::with_capacity(64 * 1024, file),
            false,
        ))
    }

    pub(super) fn push(&mut self, row: &impl Serialize) -> Result<(), String> {
        if self.1 {
            self.0.write_all(b",").map_err(|e| e.to_string())?;
        }
        serde_json::to_writer(&mut self.0, row).map_err(|e| e.to_string())?;
        self.1 = true;
        Ok(())
    }

    pub(super) fn checkpoint(self, root: &Path, report: &Value) -> Result<String, String> {
        self.checkpoint_with_arrays(root, report, Vec::new())
    }

    pub(super) fn checkpoint_with_arrays(
        self,
        root: &Path,
        report: &Value,
        mut arrays: Vec<ReportArray>,
    ) -> Result<String, String> {
        arrays.push((&["rivers"], self));
        persist_report(root, |file| {
            let mut writer = DigestWriter(file, Sha256::new());
            write_fields(&mut writer, report, arrays)?;
            Ok(format!("{:x}", writer.1.finalize()))
        })
    }

    pub(super) fn write_to(self, file: &mut impl Write, report: &Value) -> Result<(), String> {
        write_fields(file, report, vec![(&["rivers"], self)])
    }

    fn write_array(self, out: &mut impl Write) -> std::io::Result<()> {
        use std::io::Seek;
        let mut rows = self.0.into_inner().map_err(|e| e.into_error())?;
        rows.rewind()?;
        out.write_all(b"[")?;
        let mut rows = std::io::BufReader::with_capacity(256 * 1024, rows);
        std::io::copy(&mut rows, out)?;
        out.write_all(b"]")
    }
}

pub(super) type ReportArray = (&'static [&'static str], RiverRows);

fn write_fields(
    file: &mut impl Write,
    report: &Value,
    arrays: Vec<ReportArray>,
) -> Result<(), String> {
    let mut out = std::io::BufWriter::with_capacity(64 * 1024, file);
    write_object(&mut out, report, arrays)
        .and_then(|_| out.flush())
        .map_err(|e| e.to_string())
}

// Spool paths are disjoint: at most one large array per top-level section.
fn write_object(
    out: &mut impl Write,
    report: &Value,
    mut arrays: Vec<ReportArray>,
) -> std::io::Result<()> {
    let fields = report
        .as_object()
        .ok_or_else(|| std::io::Error::other("invalid checkpoint"))?;
    out.write_all(b"{")?;
    for (i, (key, value)) in fields.iter().enumerate() {
        if i > 0 {
            out.write_all(b",")?;
        }
        serde_json::to_writer(&mut *out, key)?;
        out.write_all(b":")?;
        if let Some(index) = arrays.iter().position(|(path, _)| path[0] == key) {
            let (path, rows) = arrays.swap_remove(index);
            if path.len() == 1 {
                rows.write_array(out)?;
            } else {
                write_object(out, value, vec![(&path[1..], rows)])?;
            }
        } else {
            serde_json::to_writer(&mut *out, value)?;
        }
    }
    if !arrays.is_empty() {
        return Err(std::io::Error::other("missing report array"));
    }
    out.write_all(b"}")
}

fn persist_report<T>(
    root: &Path,
    write: impl FnOnce(&mut fs::File) -> Result<T, String>,
) -> Result<T, String> {
    let mut temporary = tempfile::Builder::new()
        .prefix(".native-build-report-")
        .tempfile_in(root)
        .map_err(|e| e.to_string())?;
    let result = write(temporary.as_file_mut())?;
    temporary
        .persist(root.join("build-report.json"))
        .map_err(|e| e.to_string())?;
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn streamed_checkpoint_matches_report_encoding() {
        let root = tempfile::tempdir().unwrap();
        for rows in [
            vec![],
            vec![
                json!({"status":"ok","name":"Ä\""}),
                json!({"status":"error"}),
            ],
        ] {
            let mut file = RiverRows::new(root.path()).unwrap();
            for row in &rows {
                file.push(row).unwrap();
            }
            let mut report = json!({"a":1,"rivers":[],"z":true});
            let written = file.checkpoint(root.path(), &report).unwrap();
            assert_eq!(
                written,
                digest(&root.path().join("build-report.json")).unwrap()
            );
            report["rivers"] = Value::Array(rows);
            assert_eq!(
                fs::read(root.path().join("build-report.json")).unwrap(),
                serde_json::to_vec(&report).unwrap()
            );
        }
    }
    #[test]
    fn report_digest_matches_the_bytes_of_the_atomic_write() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("build-report.json");
        let mut value = json!({"rivers":[{"name":"Öker\n","status":"ok"}],"completed":true});
        report(root.path(), &value).unwrap();
        let original = fs::read(&path).unwrap();
        let before = report_with_digest(root.path(), &value).unwrap();
        assert_eq!(fs::read(&path).unwrap(), original);
        assert_eq!(before, digest(&path).unwrap());

        value["cache"] = json!({"reused":1});
        let after = report_with_digest(root.path(), &value).unwrap();
        assert_ne!(before, after);
        assert_eq!(after, digest(&path).unwrap());
    }

    #[test]
    fn checkpoint_timings_cover_hits_and_both_kinds_of_misses() {
        let root = tempfile::tempdir().unwrap();
        let directory = root.path().join("rivers/QTEST");
        fs::create_dir_all(&directory).unwrap();
        let mut files = Vec::new();
        for name in ["river.json", "river.geojson", "river.svg"] {
            let path = directory.join(name);
            fs::write(&path, name).unwrap();
            files.push(file(&path, &format!("rivers/QTEST/{name}"), 4096).unwrap());
        }
        let row = json!({"river_id":"QTEST","status":"ok","facts":{},"qa":{},"files":files});
        let mut measured = row.clone();
        measured["phase_seconds"] = json!({"start":1.5});
        measured["parallel"] = json!({"workers":2});
        save(&directory, "signature", Some("area"), "QTEST", &measured).unwrap();
        assert_eq!(measured["phase_seconds"]["start"], 1.5);
        let mut timings = timings::Timings::default();
        let hit = reused(
            root.path(),
            "signature",
            Some("area"),
            "QTEST",
            4096,
            &mut timings,
        )
        .unwrap();
        assert_eq!(hit.row, row);
        assert!(hit.area_current);
        assert_eq!(
            timings.report()["cache_check_seconds"]
                .as_object()
                .unwrap()
                .len(),
            2
        );
        let mut timings = timings::Timings::default();
        assert!(reused(
            root.path(),
            "changed",
            Some("area"),
            "QTEST",
            4096,
            &mut timings
        )
        .is_none());
        assert!(timings.report()["cache_check_seconds"]
            .get("checkpoint")
            .is_some());
        assert!(timings.report()["cache_check_seconds"]
            .get("artifacts")
            .is_none());
        // Same byte count, changed contents: still hash every file on a hit.
        fs::write(directory.join("river.svg"), "xxxxx.svg").unwrap();
        let mut timings = timings::Timings::default();
        assert!(reused(
            root.path(),
            "signature",
            Some("area"),
            "QTEST",
            4096,
            &mut timings
        )
        .is_none());
        assert!(timings.report()["cache_check_seconds"]
            .get("artifacts")
            .is_some());
    }
    fn request(root: &Path) -> Request {
        let input = root.join("input.pbf");
        fs::write(&input, b"input").unwrap();
        let library = root.join("runtime.so");
        fs::write(&library, b"runtime").unwrap();
        Request {
            schema_version: 127,
            incremental: false,
            finalize_from: None,
            areas: false,
            waterbodies: false,
            publication: false,
            website: None,
            paths: vec![input.to_string_lossy().into()],
            osmium_command: std::env::current_exe().unwrap().to_string_lossy().into(),
            filters: vec!["waterway".into()],
            casefold: HashMap::new(),
            whitespace: " ".into(),
            river_ids: vec!["QTEST".into()],
            selection: None,
            review: None,
            jobs: None,
            publication_bbox: None,
            model_configuration: json!({
                "features":{"geos_library":library},"start":{"geodesic_runtime":{"library":library}}}),
            svg_request: json!({"stylesheet":"css"}),
            workers: 1,
            batch_size: 1,
            retained_limit_bytes: 1024,
            file_limit_bytes: 1024,
            publication_limit_bytes: None,
            output_path: root.join("output"),
        }
    }
    #[test]
    fn cache_identity_ignores_paths_selection_and_scheduling_but_tracks_content() {
        let root = tempfile::tempdir().unwrap();
        let mut r = request(root.path());
        let original = signature(&r).unwrap();
        let renamed = root.path().join("renamed.pbf");
        fs::rename(&r.paths[0], &renamed).unwrap();
        r.paths = vec![renamed.to_string_lossy().into()];
        r.workers = 2;
        r.batch_size = 4;
        r.river_ids = vec!["QOTHER".into()];
        r.incremental = true;
        r.retained_limit_bytes *= 2;
        assert_eq!(signature(&r).unwrap(), original);
        r.svg_request["stylesheet"] = json!("changed");
        assert_ne!(signature(&r).unwrap(), original);
        r.svg_request["stylesheet"] = json!("css");
        fs::write(renamed, b"changed input").unwrap();
        assert_ne!(signature(&r).unwrap(), original);
    }
    #[test]
    fn model_signatures_reuse_input_digests_but_fresh_validation_detects_changes() {
        let root = tempfile::tempdir().unwrap();
        let mut r = request(root.path());
        r.model_configuration["finalize"] = json!({"way_river_ids":[]});
        let inputs = input_digests(&r).unwrap();
        let before = signature_with_inputs(&r, &inputs).unwrap();
        assert_eq!(before, signature(&r).unwrap());

        r.model_configuration["finalize"]["way_river_ids"] =
            json!([{"way_id":7,"river_id":"QTEST"}]);
        let links = links::Links(vec![(7, "QTEST".into())]);
        let expected = signature(&r).unwrap();
        r.model_configuration["finalize"]["way_river_ids"] = json!([]);
        let (global, river) = signatures(&r, &inputs, &links).unwrap();
        assert_ne!(global, before);
        assert_eq!(global, expected);

        fs::write(&r.paths[0], b"other").unwrap();
        assert_ne!(signature(&r).unwrap(), global);
        assert_eq!(
            signatures(&r, &inputs, &links).unwrap(),
            (global, river.clone())
        );
        assert_eq!(
            signatures(&r, &input_digests(&r).unwrap(), &links)
                .unwrap()
                .1,
            river
        );
    }

    #[test]
    fn native_runtime_and_companion_contents_bind_cache_identity() {
        let root = tempfile::tempdir().unwrap();
        let r = request(root.path());
        let original = signature(&r).unwrap();
        let companion = root.path().join("libgeos-companion.so");
        fs::write(&companion, b"v1").unwrap();
        let added = signature(&r).unwrap();
        assert_ne!(added, original);
        fs::write(&companion, b"v2").unwrap();
        assert_ne!(signature(&r).unwrap(), added);
        fs::remove_file(companion).unwrap();
        assert_eq!(signature(&r).unwrap(), original);
        fs::write(root.path().join("runtime.so"), b"v2").unwrap();
        assert_ne!(signature(&r).unwrap(), original);
    }
}
