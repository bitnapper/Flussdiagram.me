//! Lightweight supervisor: model allocations die before finalization starts.
use super::*;
use std::io::{BufReader, Read, Write};
use std::process::{Command, Stdio};

const RESULT: &str = ".native-finalization-result.json";

pub(super) fn ordinary(path: &Path) -> Result<(), String> {
    if !fs::symlink_metadata(path)
        .map_err(|e| e.to_string())?
        .file_type()
        .is_file()
    {
        return Err(format!(
            "native stage requires an ordinary file: {}",
            path.display()
        ));
    }
    Ok(())
}
struct DigestReader<R> {
    source: R,
    hash: Sha256,
}
impl<R: Read> Read for DigestReader<R> {
    fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
        let n = self.source.read(buffer)?;
        self.hash.update(&buffer[..n]);
        Ok(n)
    }
}

#[cfg(test)]
fn read_checkpoint<T: serde::de::DeserializeOwned>(
    path: &Path,
    expected_hash: &str,
) -> Result<T, String> {
    verified_read(path, expected_hash, |reader| {
        serde_json::from_reader(reader)
    })
}

pub(super) fn verified_read<T>(
    path: &Path,
    expected_hash: &str,
    parse: impl FnOnce(&mut BufReader<&mut dyn Read>) -> serde_json::Result<T>,
) -> Result<T, String> {
    ordinary(path)?;
    // Dispatch to the underlying reader once per block rather than per JSON byte.
    let mut source = DigestReader {
        source: fs::File::open(path).map_err(|e| e.to_string())?,
        hash: Sha256::new(),
    };
    let mut reader = BufReader::with_capacity(64 * 1024, &mut source as &mut dyn Read);
    let parsed = parse(&mut reader);
    // On a parse error the reader may have stopped early. Finish hashing so
    // changed checkpoints are rejected even when the JSON is malformed.
    if parsed.is_err() {
        std::io::copy(&mut reader, &mut std::io::sink()).map_err(|e| e.to_string())?;
    }
    let actual_hash = format!("{:x}", source.hash.finalize());
    if actual_hash != expected_hash {
        return Err("native finalization checkpoint changed".into());
    }
    parsed.map_err(|e| e.to_string())
}

// A stable external lock survives the gap between child processes and a new
// output's rollback. Keep its inode after unlocking to avoid split-lock races.
fn lock(root: &Path) -> Result<fs::File, String> {
    let absolute = if root.is_absolute() {
        root.to_owned()
    } else {
        std::env::current_dir()
            .map_err(|e| e.to_string())?
            .join(root)
    };
    let parent = absolute
        .parent()
        .ok_or("missing output parent")?
        .canonicalize()
        .map_err(|e| e.to_string())?;
    let normalized = parent.join(absolute.file_name().ok_or("missing output name")?);
    let key = format!(
        "{:x}",
        Sha256::digest(normalized.to_string_lossy().as_bytes())
    );
    // Keep the lock outside the output even when the output itself is named var.
    let mut directory = parent.clone();
    if normalized != parent.join("var") {
        for component in ["var", "locks"] {
            directory.push(component);
            match fs::create_dir(&directory) {
                Ok(()) => (),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(e.to_string()),
            }
            if !fs::symlink_metadata(&directory)
                .map_err(|e| e.to_string())?
                .is_dir()
            {
                return Err(format!("invalid lock directory: {}", directory.display()));
            }
        }
    }
    let path = directory.join(format!(".native-run-{key}.lock"));
    if fs::symlink_metadata(&path).is_ok() {
        ordinary(&path)?;
    }
    let file = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .map_err(|e| e.to_string())?;
    file.try_lock()
        .map_err(|e| format!("native build is locked: {e:?}"))?;
    Ok(file)
}
fn child(stage: &str, input: &Value) -> Result<(), String> {
    child_output(stage, input, Stdio::null())
}

pub(in crate::worker_protocol) fn child_output(
    stage: &str,
    input: impl serde::Serialize,
    stdout: Stdio,
) -> Result<(), String> {
    let mut child = Command::new(std::env::current_exe().map_err(|e| e.to_string())?)
        .args(["--native-build-stage", stage])
        .stdin(Stdio::piped())
        .stdout(stdout)
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| e.to_string())?;
    eprintln!("Rust: isolated {stage} process started; pid={}", child.id());
    let written = {
        let mut stdin = std::io::BufWriter::new(child.stdin.take().ok_or("missing stage input")?);
        serde_json::to_writer(&mut stdin, &input)
            .map_err(std::io::Error::from)
            .and_then(|_| stdin.flush())
    };
    drop(input);
    if let Err(error) = written {
        let _ = child.kill();
        let _ = child.wait();
        return Err(format!("native {stage} input failed: {error}"));
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    if !status.success() {
        return Err(format!(
            "native {stage} process failed ({status}); completed river checkpoints are retained"
        ));
    }
    eprintln!("Rust: isolated {stage} process exited; pid={}", child.id());
    Ok(())
}
pub(crate) fn run(mut plan: Value, cli: Option<bool>) -> Result<BuildOutput, String> {
    let mut r: Request = serde_json::from_value(plan.clone()).map_err(|e| e.to_string())?;
    if let Some(config) = &mut r.review {
        review::State::apply(config, &mut plan)?;
    }
    validate(&r)?;
    // Replay validates source/destination before touching either tree and has
    // its own source lock plus exclusive destination creation.
    if r.finalize_from.is_some() {
        return replay::run(r, plan);
    }
    let _run_lock = lock(&r.output_path)?;
    if !(r.waterbodies || r.publication) {
        return super::run_stage(r, plan, None, false).map(BuildOutput::Json);
    }
    let started = Instant::now();
    let profile_cache = std::env::var("FLUSSDIAGRAMME_NATIVE_PROFILE_CACHE").as_deref() == Ok("1");
    if profile_cache {
        eprintln!("Rust: profiling per-river cache; whole-build reuse disabled");
    }
    // Receipt preparation must not prevent the normal build (e.g. invalid web
    // assets are reported by finalization after recoverable river checkpoints).
    let reuse_input = if r.incremental && r.output_path.is_dir() && !profile_cache {
        let _output_lock = cache::initialize(&r.output_path, true)?;
        let _review_lock = r.review.as_ref().map(review::State::open).transpose()?;
        let checking = Instant::now();
        let input = noop::input(&r, &plan).ok();
        if cli == Some(true) {
            eprintln!(
                "Rust: verification inputs={:.3}s",
                checking.elapsed().as_secs_f64()
            );
        }
        if let Some((report, receipt)) =
            input.as_ref().and_then(|input| noop::reuse(&r, input, cli))
        {
            let writing = Instant::now();
            let (output, report_digest) = report.persist(&r.output_path)?;
            if cli == Some(true) {
                eprintln!(
                    "Rust: verification report_write={:.3}s",
                    writing.elapsed().as_secs_f64()
                );
            }
            noop::update_report(&r, receipt, &report_digest)?;
            return Ok(output);
        }
        input
    } else {
        noop::input(&r, &plan).ok()
    };
    let snapshot = (crate::runtime_profile::memory_option("FLUSSDIAGRAMME_FINALIZATION_ARCHIVE"))
        .then(|| {
            tempfile::Builder::new()
                .prefix(".regional-snapshot-")
                .tempdir_in(
                    r.output_path
                        .parent()
                        .ok_or_else(|| std::io::Error::other("missing output parent"))?,
                )
        })
        .transpose()
        .map_err(|e| e.to_string())?;
    let root = snapshot.as_ref().map(|dir| dir.path());
    if let Some(path) = root {
        child("models", &json!({"plan":plan,"snapshot":path}))?;
    } else {
        child("models", &plan)?;
    }
    let report_path = r.output_path.join("build-report.json");
    ordinary(&report_path)?;
    let checkpoint_hash = cache::digest(&report_path)?;
    child(
        "finalize",
        &json!({"plan":&plan,"report_sha256":checkpoint_hash,"snapshot":root}),
    )?;
    drop(snapshot);
    // Read the large QA/report tree only after BOTH memory-heavy children exit.
    let _output_lock = cache::initialize(&r.output_path, true)?;
    let phase = memory::Phase::start("build_report");
    let result_path = r.output_path.join(RESULT);
    let result = report::Finalization::read(&result_path, &checkpoint_hash)?;
    let mut streamed = report::Report::read(&report_path, &checkpoint_hash, cli, false)?;
    if streamed.fields["schema_version"] != 127
        || streamed.fields["finalization_pending"] != true
        || streamed.fields["completed"] != false
    {
        return Err("invalid model checkpoint".into());
    }
    let mut result = result.merge(&mut streamed);
    let report = &mut streamed.fields;
    report["processes"] = json!({"models":report["model_process_id"],
        "finalization":result["process_id"],"supervisor":std::process::id()});
    report["timings"]["model_process_seconds"] = report["timings"]["total_seconds"].take();
    report["timings"]["finalization_seconds"] = result["seconds"].take();
    report["timings"]["finalization_import_seconds"] = result["import_seconds"].take();
    report["timings"]["total_seconds"] = json!(started.elapsed().as_secs_f64());
    for key in [
        "finalization_pending",
        "finalization_signature",
        "finalization_input_signature",
        "model_process_id",
    ] {
        report
            .as_object_mut()
            .ok_or("invalid checkpoint report")?
            .remove(key);
    }
    report["completed"] = json!(true);
    fs::remove_file(result_path).map_err(|e| e.to_string())?;
    // Publication has committed. Hold both locks until the new cache tree
    // and its whole-build receipt have been recorded.
    let cleanup = cache::prune(&r, report, &streamed.river_ids, streamed.successful)?;
    if !cleanup.is_null() {
        report["cleanup"] = cleanup;
    }
    let review_digest = report["review_state_sha256"].clone();
    let (output, report_digest) = streamed.persist(&r.output_path)?;
    // A failed receipt write must not turn a completed build into a failure.
    if let Some(before) = reuse_input {
        let saved = (|| {
            let _review_lock = r.review.as_ref().map(review::State::open).transpose()?;
            noop::save(&r, &plan, &review_digest, &before, &report_digest)
        })();
        if let Err(error) = saved {
            eprintln!("Rust: early reuse checkpoint unavailable: {error}");
        }
    }
    phase.complete();
    Ok(output)
}

#[derive(Deserialize)]
struct Checkpoint {
    schema_version: u32,
    completed: bool,
    finalization_pending: bool,
    finalization_signature: String,
    finalization_input_signature: String,
    runtime: Value,
    dataset_counts: Value,
}

pub(super) struct CheckpointRivers {
    file: fs::File,
    index: Vec<(Box<str>, u64)>,
}

// Pass the output directory through serde so large regions never spill to /tmp.
struct CheckpointReader<'a>(&'a Path, Option<&'a mut replay::Rows>);
struct RiverReader<'a>(&'a Path, Option<&'a mut replay::Rows>);

impl<'de> serde::de::Visitor<'de> for CheckpointReader<'_> {
    type Value = (Value, CheckpointRivers);

    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("a finalization checkpoint")
    }

    fn visit_map<A: serde::de::MapAccess<'de>>(
        mut self,
        mut map: A,
    ) -> Result<Self::Value, A::Error> {
        use serde::de::Error;
        let mut fields = serde_json::Map::new();
        let mut rivers = None;
        while let Some(key) = map.next_key::<String>()? {
            match key.as_str() {
                "rivers" => {
                    if rivers.is_some() {
                        return Err(A::Error::duplicate_field("rivers"));
                    }
                    rivers = Some(map.next_value_seed(RiverReader(self.0, self.1.as_deref_mut()))?);
                }
                "selection" if self.1.is_some() => {
                    // Ignore potentially millions of selected IDs during replay.
                    #[derive(Deserialize, serde::Serialize)]
                    struct Bounds {
                        #[serde(default)]
                        region_bbox: Value,
                    }
                    let bounds = map.next_value::<Option<Bounds>>()?;
                    if fields.insert(key, json!(bounds)).is_some() {
                        return Err(A::Error::duplicate_field("selection"));
                    }
                }
                "publication_bbox" if self.1.is_some() => {
                    if fields.insert(key, map.next_value()?).is_some() {
                        return Err(A::Error::duplicate_field("publication_bbox"));
                    }
                }
                "schema_version"
                | "completed"
                | "finalization_pending"
                | "finalization_signature"
                | "finalization_input_signature"
                | "runtime"
                | "dataset_counts" => {
                    if fields.insert(key, map.next_value()?).is_some() {
                        return Err(A::Error::custom("duplicate checkpoint field"));
                    }
                }
                _ => {
                    map.next_value::<serde::de::IgnoredAny>()?;
                }
            }
        }
        Ok((
            Value::Object(fields),
            rivers.ok_or_else(|| A::Error::missing_field("rivers"))?,
        ))
    }
}

fn read_pending(path: &Path, digest: &str) -> Result<(Checkpoint, CheckpointRivers), String> {
    let root = path.parent().ok_or("missing checkpoint directory")?;
    verified_read(path, digest, |reader| {
        CheckpointReader(root, None).parse(reader)
    })
}

impl CheckpointReader<'_> {
    fn parse<T: serde::de::DeserializeOwned>(
        self,
        reader: impl Read,
    ) -> serde_json::Result<(T, CheckpointRivers)> {
        use serde::Deserializer;
        let mut parser = serde_json::Deserializer::from_reader(reader);
        let (fields, rows) = parser.deserialize_map(self)?;
        parser.end()?;
        Ok((serde_json::from_value(fields)?, rows))
    }
}

// The locked replay source has no external checkpoint digest. Record the
// hash of exactly the bytes parsed for provenance, without reopening it.
pub(super) fn read_replay<T: serde::de::DeserializeOwned>(
    path: &Path,
    root: &Path,
    replay: &mut replay::Rows,
) -> Result<(T, CheckpointRivers, String), String> {
    let mut source = DigestReader {
        source: fs::File::open(path).map_err(|e| e.to_string())?,
        hash: Sha256::new(),
    };
    let (meta, files) = CheckpointReader(root, Some(replay))
        .parse(BufReader::with_capacity(64 * 1024, &mut source))
        .map_err(|e| e.to_string())?;
    Ok((meta, files, format!("{:x}", source.hash.finalize())))
}

impl<'de> serde::de::DeserializeSeed<'de> for RiverReader<'_> {
    type Value = CheckpointRivers;

    fn deserialize<D: serde::Deserializer<'de>>(self, de: D) -> Result<Self::Value, D::Error> {
        de.deserialize_seq(self)
    }
}

impl<'de> serde::de::Visitor<'de> for RiverReader<'_> {
    type Value = CheckpointRivers;

    fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("a list of finalization rivers")
    }

    fn visit_seq<A: serde::de::SeqAccess<'de>>(
        mut self,
        mut seq: A,
    ) -> Result<Self::Value, A::Error> {
        use serde::de::Error;
        #[derive(Deserialize, serde::Serialize)]
        struct River {
            #[serde(default)]
            files: Vec<Value>,
            river_id: Box<str>,
            status: String,
        }

        let file = tempfile::tempfile_in(self.0).map_err(A::Error::custom)?;
        let mut writer = std::io::BufWriter::with_capacity(256 * 1024, file);
        let mut index = Vec::new();
        let mut buffer = Vec::new();
        let mut offset = 0u64;
        while let Some(river) = seq.next_element::<River>()? {
            if !identity(&river.river_id) {
                return Err(A::Error::custom(
                    "invalid finalization river identity/status",
                ));
            }
            let position = match river.status.as_str() {
                "ok" => {
                    // Compact JSON has no literal newlines and preserves signature ordering.
                    buffer.clear();
                    serde_json::to_writer(&mut buffer, &river.files).map_err(A::Error::custom)?;
                    buffer.push(b'\n');
                    writer.write_all(&buffer).map_err(A::Error::custom)?;
                    let start = offset;
                    offset += buffer.len() as u64;
                    start
                }
                "error" | "deferred" | "review_required" => u64::MAX,
                _ => {
                    return Err(A::Error::custom(
                        "invalid finalization river identity/status",
                    ))
                }
            };
            if let Some(rows) = &mut self.1 {
                rows.push(&river, &river.status).map_err(A::Error::custom)?;
            }
            index.push((river.river_id, position));
        }
        index.sort_unstable_by(|a, b| a.0.cmp(&b.0));
        if index.windows(2).any(|pair| pair[0].0 == pair[1].0) {
            return Err(A::Error::custom("duplicate finalization river identity"));
        }
        index.retain(|(_, position)| *position != u64::MAX);
        let file = writer.into_inner().map_err(A::Error::custom)?;
        Ok(CheckpointRivers { file, index })
    }
}

impl CheckpointRivers {
    pub(super) fn len(&self) -> usize {
        self.index.len()
    }

    pub(super) fn visit(
        &self,
        mut emit: impl FnMut(&str, &serde_json::value::RawValue) -> Result<(), String>,
    ) -> Result<(), String> {
        use std::io::{BufRead, Seek, SeekFrom};
        let mut reader = BufReader::new(&self.file);
        reader.rewind().map_err(|e| e.to_string())?;
        let mut position = 0;
        let mut buffer = Vec::new();
        for (id, offset) in &self.index {
            if position != *offset {
                reader
                    .seek(SeekFrom::Start(*offset))
                    .map_err(|e| e.to_string())?;
            }
            buffer.clear();
            let bytes = reader
                .read_until(b'\n', &mut buffer)
                .map_err(|e| e.to_string())?;
            if buffer.pop() != Some(b'\n') {
                return Err("truncated finalization file list".into());
            }
            position = offset + bytes as u64;
            emit(
                id,
                serde_json::from_slice(&buffer).map_err(|e| e.to_string())?,
            )?;
        }
        Ok(())
    }
}

impl serde::Serialize for CheckpointRivers {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::{Error, SerializeMap};
        let mut map = serializer.serialize_map(Some(self.index.len()))?;
        self.visit(|id, files| map.serialize_entry(id, files).map_err(|e| e.to_string()))
            .map_err(S::Error::custom)?;
        map.end()
    }
}

#[test]
fn streamed_checkpoint_keeps_only_successes_and_checks_all_ids() {
    fn parse(input: &str) -> serde_json::Result<CheckpointRivers> {
        use serde::de::DeserializeSeed;
        let dir = tempfile::tempdir().unwrap();
        RiverReader(dir.path(), None).deserialize(&mut serde_json::Deserializer::from_str(input))
    }
    assert!(parse("[]").unwrap().index.is_empty());
    let rows = parse(
        r#"[
        {"river_id":"Q9","status":"ok","files":[{"path":"Ö", "bytes":2}]},
        {"river_id":"W2","status":"deferred"},
        {"river_id":"Q1","status":"ok","files":[]},
        {"river_id":"R3","status":"review_required"},
        {"river_id":"Q8","status":"error"}
    ]"#,
    )
    .unwrap();
    assert_eq!(
        serde_json::to_string(&rows).unwrap(),
        r#"{"Q1":[],"Q9":[{"bytes":2,"path":"Ö"}]}"#
    );
    for first in ["ok", "error", "deferred", "review_required"] {
        for last in ["ok", "error", "deferred", "review_required"] {
            let duplicate =
                json!([{"river_id":"Q1","status":first},{"river_id":"Q1","status":last}]);
            assert!(parse(&duplicate.to_string()).is_err());
        }
    }
    for bad in [
        r#"[{"river_id":"Q1","status":"unknown"}]"#,
        r#"[{"river_id":"Q../","status":"ok"}]"#,
        r#"[{"river_id":"Q1","status":"error","files":{}}]"#,
    ] {
        assert!(parse(bad).is_err());
    }
}

#[test]
fn disk_rows_replay_sorted_lists_and_propagate_read_errors() {
    use serde::de::DeserializeSeed;
    let dir = tempfile::tempdir().unwrap();
    let large = json!([{"path":"Ö\n".repeat(8192), "bytes":42}]);
    let input = json!([
        {"river_id":"Q9","status":"ok","files":large},
        {"river_id":"Q2","status":"ok","files":[]},
        {"river_id":"Q1","status":"ok","files":[{"path":"a"}]}
    ])
    .to_string();
    let rows = RiverReader(dir.path(), None)
        .deserialize(&mut serde_json::Deserializer::from_str(&input))
        .unwrap();
    let expected = json!({"Q1":[{"path":"a"}],"Q2":[],"Q9":large});
    let path = dir.path().join("rows.json");
    let digest = write_catalogue_rows(&path, &rows).unwrap();
    assert_eq!(
        fs::read(&path).unwrap(),
        serde_json::to_vec(&expected).unwrap()
    );
    assert_eq!(
        read_catalogue_ids(&path, &digest).unwrap(),
        ["Q1", "Q2", "Q9"]
    );
    assert_eq!(
        waterbodies::signature("base", &rows).unwrap(),
        waterbodies::signature("base", &expected).unwrap()
    );
    rows.file.set_len(1).unwrap();
    assert!(waterbodies::signature("base", &rows).is_err());
    drop(rows);
    fs::remove_file(path).unwrap();
    assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 0);
}

#[test]
fn pending_checkpoint_checks_required_fields_duplicates_and_trailing_bytes() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("report.json");
    let fields = r#""schema_version":127,"completed":false,"finalization_pending":true,"finalization_signature":"a","finalization_input_signature":"b","runtime":{},"dataset_counts":{}"#;
    let read = |input: String| {
        fs::write(&path, &input).unwrap();
        read_pending(&path, &format!("{:x}", Sha256::digest(input.as_bytes())))
    };
    assert!(read(format!(r#"{{"rivers":[],{fields},"extra":[1]}}"#)).is_ok());
    assert!(read(format!("{{{fields}}}")).is_err());
    assert!(read(format!(r#"{{{fields},"rivers":[],"rivers":[]}}"#)).is_err());
    assert!(read(format!(r#"{{{fields},"rivers":[],"completed":false}}"#)).is_err());
    assert!(read(format!(r#"{{{fields},"rivers":[]}} true"#)).is_err());
    assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
}

pub(crate) fn stage(stage: &str, value: Value) -> Result<(), String> {
    match stage {
        "runtime-check" => crate::runtime_profile::check_libraries(value),
        "region" => super::region_stage(value),
        "region-import" => super::region_import_stage(value),
        "models" => {
            let (value, snapshot) = if value.get("snapshot").is_some() {
                let mut envelope = value;
                (
                    envelope["plan"].take(),
                    serde_json::from_value(envelope["snapshot"].take())
                        .map_err(|e| e.to_string())?,
                )
            } else {
                (value, None)
            };
            let r: Request = serde_json::from_value(value.clone()).map_err(|e| e.to_string())?;
            if r.finalize_from.is_some() {
                return Err("replay cannot be a model stage".into());
            }
            super::run_stage(r, value, snapshot, true)?;
            Ok(())
        }
        "batch" => run_batch(value),
        "shared-pbf" => {
            #[derive(serde::Deserialize)]
            struct SharedPbf {
                paths: Vec<String>,
                filters: Vec<String>,
                targets: Vec<String>,
                boundaries: bool,
            }
            let input: SharedPbf = serde_json::from_value(value).map_err(|e| e.to_string())?;
            crate::pbf::shared::prepare(
                &input.paths,
                &input.filters,
                &input.targets,
                input.boundaries,
            )
        }
        "river-svg" => {
            let (id, model, svg): (String, Value, Value) =
                serde_json::from_value(value).map_err(|e| e.to_string())?;
            crate::river_document::retained_file_owned(model, &id, svg)?;
            Ok(())
        }
        "area-enrich" => {
            let path: PathBuf =
                serde_json::from_value(value["archive"].clone()).map_err(|e| e.to_string())?;
            let file = fs::File::open(path).map_err(|e| e.to_string())?;
            let (request, signature, bytes) = crate::areas::Request::prepared(file, &value)?;
            if value["signature"] != signature {
                return Err("area archive signature changed".into());
            }
            let index = crate::areas::Index::start(request, bytes)?;
            crate::area_json::enrich(value["request"].clone(), &index)?;
            Ok(())
        }
        "areas" => {
            crate::areas::prepare(value)?;
            eprintln!("Rust: area preparation completed; {}", memory::status());
            Ok(())
        }
        "finalize" => finalize(value),
        "catalogue" => catalogue_stage(value),
        _ => Err("invalid native build stage".into()),
    }
}
fn finalize(mut value: Value) -> Result<(), String> {
    let plan = value["plan"].take();
    let r: Request = serde_json::from_value(plan.clone()).map_err(|e| e.to_string())?;
    validate(&r)?;
    if r.finalize_from.is_some() {
        return Err("replay cannot be a finalization stage".into());
    }
    let started = Instant::now();
    let _lock = cache::initialize(&r.output_path, true)?;
    let report_path = r.output_path.join("build-report.json");
    let report_hash = value["report_sha256"]
        .as_str()
        .ok_or("native finalization checkpoint changed")?;
    let (checkpoint, rows) = read_pending(&report_path, report_hash)?;
    if checkpoint.schema_version != 127 || checkpoint.completed || !checkpoint.finalization_pending
    {
        return Err("native finalization requires a pending model checkpoint".into());
    }
    // Even compatible workers must not be mixed within a pending build.
    if cache::signature(&r)? != checkpoint.finalization_input_signature
        || checkpoint.runtime["sha256"] != cache::runtime_identity()?["sha256"]
    {
        return Err("native finalization input/runtime changed since model processing".into());
    }
    // Never open paths from a report until its digest and runtime are verified.
    rows.visit(|id, raw| {
        let files: Vec<Value> = serde_json::from_str(raw.get()).map_err(|e| e.to_string())?;
        if files.len() != r.river_files().len() {
            return Err("invalid finalization file list".into());
        }
        let root = r.output_path.join("rivers").join(id);
        cache::directory(&root)?;
        for (&name, ack) in r.river_files().iter().zip(&files) {
            let path = root.join(name);
            ordinary(&path)?;
            if file(&path, &format!("rivers/{id}/{name}"), r.file_limit_bytes)? != *ack {
                return Err(format!(
                    "finalization artifact checksum mismatch: {}",
                    path.display()
                ));
            }
        }
        Ok(())
    })?;
    if r.incremental && r.waterbodies && r.publication {
        if let Some(water) = waterbodies::cached(&r, &rows, &checkpoint.finalization_signature)? {
            if let Some(publication) =
                publication::cached(&r, &rows, &checkpoint.finalization_signature, &water)?
            {
                eprintln!("Rust: finalization snapshots reused; PBF import skipped");
                return write_result(&r, report_hash, started, 0.0, water, publication);
            }
        }
    }
    let staging = tempfile::Builder::new()
        .prefix(".flussdiagramme-build-")
        .tempdir_in(&r.output_path)
        .map_err(|e| e.to_string())?;
    let (water, publication, import_seconds) = isolated_catalogue(
        &r,
        plan,
        (rows.len(), rows),
        &checkpoint.finalization_signature,
        &checkpoint.dataset_counts,
        staging.path(),
        value["snapshot"].clone(),
    )?;
    staging.close().map_err(|e| e.to_string())?;
    write_result(&r, report_hash, started, import_seconds, water, publication)
}

pub(super) fn isolated_catalogue(
    r: &Request,
    plan: Value,
    (river_count, rows): (usize, impl serde::Serialize),
    base: &str,
    counts: &Value,
    staging: &Path,
    snapshot: Value,
) -> Result<(publication::Publication, publication::Publication, f64), String> {
    let mut input = json!({"snapshot":snapshot,"staging":staging,"base":base,"counts":counts,"bbox":r.publication_bbox});
    input["plan"] = plan;
    let path = staging.join("rows.json");
    let digest = write_catalogue_rows(&path, &rows)?;
    // Hash the canonical rows here while they are already available.
    // The geometry phase needs only the successful IDs and this signature.
    if r.waterbodies {
        input["water_signature"] = json!(waterbodies::signature(base, &rows)?);
    }
    drop(rows);
    input["rows_sha256"] = json!(digest);
    memory::release_unused("catalogue_rows");
    eprintln!("Rust: catalogue rows released; {}", memory::status());
    // The test harness cannot dispatch CLI stages.
    #[cfg(test)]
    catalogue_stage(input)?;
    #[cfg(not(test))]
    child("catalogue", &input)?;
    let file = fs::File::open(staging.join("handoff.json")).map_err(|e| e.to_string())?;
    let (water, pending, seconds): (publication::Publication, publication::Publication, f64) =
        serde_json::from_reader(BufReader::new(file)).map_err(|e| e.to_string())?;
    let publication = publication::resume(
        r,
        &CatalogueHandoff {
            path: &path,
            digest: &digest,
        },
        river_count,
        base,
        &water,
        staging,
        pending,
    )?;
    Ok((water, publication, seconds))
}

#[cfg(test)]
type CatalogueFiles = BTreeMap<String, Box<serde_json::value::RawValue>>;

// Hash the exact bytes being written. All readers check the same digest
// before using the file, even if the staged path has been replaced.
fn write_catalogue_rows(path: &Path, rows: &impl serde::Serialize) -> Result<String, String> {
    let file = fs::File::create_new(path).map_err(|e| e.to_string())?;
    let mut writer = std::io::BufWriter::new(cache::DigestWriter(file, Sha256::new()));
    serde_json::to_writer(&mut writer, rows).map_err(|e| e.to_string())?;
    let cache::DigestWriter(_, digest) = writer.into_inner().map_err(|e| e.to_string())?;
    Ok(format!("{:x}", digest.finalize()))
}

// The writer serializes a sorted map. Visit it in that same order, retaining
// at most one raw file list when replaying the publication signature.
struct CatalogueHandoff<'a> {
    path: &'a Path,
    digest: &'a str,
}

impl CatalogueHandoff<'_> {
    fn visit<T: serde::de::DeserializeOwned>(
        &self,
        emit: impl FnMut(String, T) -> Result<(), String>,
    ) -> Result<(), String> {
        use serde::de::{Error, MapAccess, Visitor};
        use serde::Deserializer;
        struct Rows<F, T>(F, std::marker::PhantomData<T>);
        impl<'de, F, T> Visitor<'de> for Rows<F, T>
        where
            F: FnMut(String, T) -> Result<(), String>,
            T: Deserialize<'de>,
        {
            type Value = ();
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a map of river IDs to file lists")
            }
            fn visit_map<A: MapAccess<'de>>(mut self, mut map: A) -> Result<(), A::Error> {
                while let Some((id, files)) = map.next_entry()? {
                    (self.0)(id, files).map_err(A::Error::custom)?;
                }
                Ok(())
            }
        }
        verified_read(self.path, self.digest, |reader| {
            let mut de = serde_json::Deserializer::from_reader(reader);
            de.deserialize_map(Rows(emit, std::marker::PhantomData::<T>))?;
            de.end()
        })
    }
}

impl serde::Serialize for CatalogueHandoff<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::{Error, SerializeMap};
        let mut map = serializer.serialize_map(None)?;
        self.visit(|id, files: Box<serde_json::value::RawValue>| {
            map.serialize_entry(&id, &files).map_err(|e| e.to_string())
        })
        .map_err(S::Error::custom)?;
        map.end()
    }
}

fn read_catalogue_ids(path: &Path, digest: &str) -> Result<Vec<String>, String> {
    let mut ids = Vec::new();
    CatalogueHandoff { path, digest }
        .visit(|id, _: serde::de::IgnoredAny| {
            if ids.last().is_some_and(|last| last >= &id) {
                return Err("catalogue IDs are not strictly sorted".into());
            }
            ids.push(id);
            Ok(())
        })
        .map_err(|e| format!("reading catalogue IDs: {e}"))?;
    Ok(ids)
}

#[derive(serde::Serialize)]
#[serde(transparent)]
struct CatalogueSelection<'a> {
    handoff: CatalogueHandoff<'a>,
    #[serde(skip)]
    ids: Vec<String>,
}

impl publication::RiverSelection for CatalogueSelection<'_> {
    fn ids(&self) -> impl ExactSizeIterator<Item = &String> {
        self.ids.iter()
    }

    fn contains(&self, id: &str) -> bool {
        self.ids
            .binary_search_by(|key| key.as_str().cmp(id))
            .is_ok()
    }
}

#[test]
fn catalogue_rows_reject_replaced_or_truncated_handoff() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("rows.json");
    let rows = [json!({"river_id":"Q9","status":"ok","files":[{"path":"Ö/9"}]})];
    let digest = write_catalogue_rows(&path, &cache::successful_files(&rows)).unwrap();
    assert_eq!(digest, cache::digest(&path).unwrap());
    assert_eq!(read_catalogue_ids(&path, &digest).unwrap(), ["Q9"]);
    for changed in [r#"{"Q9":[]}"#, "{"] {
        fs::write(&path, changed).unwrap();
        assert!(serde_json::to_vec(&CatalogueHandoff {
            path: &path,
            digest: &digest
        })
        .unwrap_err()
        .to_string()
        .contains("checkpoint changed"));
        assert!(read_catalogue_ids(&path, &digest)
            .unwrap_err()
            .contains("checkpoint changed"));
    }
}

#[test]
fn catalogue_handoff_preserves_signature_bytes() {
    let rows = [
        json!({"river_id":"Q9","status":"ok","files":[{"path":"Ö/9","bytes":123}]}),
        json!({"river_id":"Q2","status":"error"}),
        json!({"river_id":"Q1","status":"ok","files":[]}),
    ];
    let bytes = serde_json::to_vec(&cache::successful_files(&rows)).unwrap();
    let files: CatalogueFiles = serde_json::from_reader(bytes.as_slice()).unwrap();
    assert_eq!(
        files.keys().map(String::as_str).collect::<Vec<_>>(),
        ["Q1", "Q9"]
    );
    assert_eq!(serde_json::to_vec(&files).unwrap(), bytes);
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("rows.json");
    for expected in [
        bytes,
        b"{}".to_vec(),
        format!(r#"{{"Q1":[{{"path":"{}"}}]}}"#, "x".repeat(100_000)).into_bytes(),
    ] {
        fs::write(&path, &expected).unwrap();
        let digest = cache::digest(&path).unwrap();
        let stream = CatalogueHandoff {
            path: &path,
            digest: &digest,
        };
        assert_eq!(serde_json::to_vec(&stream).unwrap(), expected);
        let rows: CatalogueFiles = read_checkpoint(&path, &digest).unwrap();
        assert_eq!(
            read_catalogue_ids(&path, &digest).unwrap(),
            rows.into_keys().collect::<Vec<_>>()
        );
    }
    fs::write(&path, b"{}{}").unwrap();
    let digest = cache::digest(&path).unwrap();
    assert!(serde_json::to_vec(&CatalogueHandoff {
        path: &path,
        digest: &digest
    })
    .is_err());
    assert!(read_catalogue_ids(&path, &digest).is_err());
}

#[test]
fn compact_selection_matches_sorted_map_and_rejects_bad_order() {
    use publication::RiverSelection;
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("rows.json");
    for keys in [vec![], vec!["Q1", "Q10", "Q2", "R-7", "W99"]] {
        let rows: BTreeMap<_, _> = keys
            .iter()
            .map(|id| (id.to_string(), json!([{"path":id}])))
            .collect();
        let digest = write_catalogue_rows(&path, &rows).unwrap();
        let selection = CatalogueSelection {
            handoff: CatalogueHandoff {
                path: &path,
                digest: &digest,
            },
            ids: read_catalogue_ids(&path, &digest).unwrap(),
        };
        assert_eq!(selection.ids().len(), rows.len());
        assert!(selection.ids().eq(rows.keys()));
        for id in ["Q0", "Q1", "Q10", "Q11", "Q2", "R-7", "W99", "Z"] {
            assert_eq!(selection.contains(id), rows.contains_key(id));
        }
        assert_eq!(
            serde_json::to_vec(&selection).unwrap(),
            serde_json::to_vec(&rows).unwrap()
        );
        fs::write(&path, b"{} ").unwrap();
        assert!(serde_json::to_vec(&selection).is_err());
        fs::remove_file(&path).unwrap();
    }
    for bad in [r#"{"Q2":[],"Q10":[]}"#, r#"{"Q1":[],"Q1":[]}"#] {
        fs::write(&path, bad).unwrap();
        let digest = cache::digest(&path).unwrap();
        assert!(read_catalogue_ids(&path, &digest)
            .unwrap_err()
            .contains("strictly sorted"));
    }
}

fn catalogue_stage(mut value: Value) -> Result<(), String> {
    let mut r: Request = serde_json::from_value(value["plan"].take()).map_err(|e| e.to_string())?;
    r.publication_bbox = serde_json::from_value(value["bbox"].take()).map_err(|e| e.to_string())?;
    validate(&r)?;
    let staging: PathBuf =
        serde_json::from_value(value["staging"].take()).map_err(|e| e.to_string())?;
    if staging.parent() != Some(r.output_path.as_path()) {
        return Err("invalid catalogue staging directory".into());
    }
    let base = value["base"]
        .as_str()
        .ok_or("missing catalogue signature")?;
    let digest = value["rows_sha256"]
        .as_str()
        .ok_or("missing catalogue rows digest")?;
    let rows_path = staging.join("rows.json");
    // Verify before importing. Both publishers share this sorted ID list.
    let ids = if r.waterbodies || r.publication {
        read_catalogue_ids(&rows_path, digest)?
    } else {
        CatalogueHandoff {
            path: &rows_path,
            digest,
        }
        .visit(|_, _: serde::de::IgnoredAny| Ok(()))?;
        Vec::new()
    };
    let phase = memory::Phase::start("finalization_import");
    let import_started = Instant::now();
    let mut store = Store::empty(r.retained_limit_bytes);
    let snapshot: Option<PathBuf> =
        serde_json::from_value(value["snapshot"].clone()).map_err(|e| e.to_string())?;
    let mut groups = None;
    let imported = if let Some(root) = snapshot {
        let (imported, saved) = region_snapshot::load(&root, &staging, &mut store)?;
        groups = Some(saved);
        imported
    } else {
        store.import_pbf(
            "region".into(),
            r.paths.clone(),
            r.osmium_command.clone(),
            r.filters.clone(),
            PbfImportOptions {
                index_nodes: true,
                casefold: r.casefold.clone(),
                whitespace: r.whitespace.clone(),
                preserve_tag_order: true,
                mode: crate::pbf::ImportMode::Regional,
            },
            mapped_node_dir(&staging),
        )?
    };
    let import_seconds = import_started.elapsed().as_secs_f64();
    if imported["dataset_counts"] != value["counts"] {
        return Err("finalization dataset counts changed".into());
    }
    // Only the isolated finalizer owns this dataset. Waterbody selection
    // needs way and relation order, but never exports node records.
    // record_json still needs the original way and relation tag order.
    let (region, estimate, _) = store
        .datasets
        .get_mut("region")
        .ok_or("missing finalization region")?;
    if let Some(data) = std::sync::Arc::get_mut(region) {
        data.node_tags = Default::default();
        if let Some(tags) = &mut data.tag_orders {
            tags.nodes = Default::default();
        }
        let remaining = Store::estimated_dataset_bytes(data);
        store.dataset_bytes = store
            .dataset_bytes
            .saturating_sub(*estimate)
            .saturating_add(remaining);
        *estimate = remaining;
    }
    phase.complete();
    let rivers = if r.publication && (r.waterbodies || groups.is_some()) {
        let phase = memory::Phase::start("stage_rivers");
        let file = publication::stage_rivers(&store, &r, &staging, groups.as_ref())?;
        phase.complete();
        Some(file)
    } else {
        None
    };
    let water = if r.waterbodies {
        let phase = memory::Phase::start("waterbodies");
        let signature = value["water_signature"]
            .as_str()
            .ok_or("missing waterbody signature")?;
        let result = waterbodies::publish(
            &mut store,
            &r,
            &ids,
            signature.to_owned(),
            &staging,
            true,
            groups.as_ref(),
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false}).into()
    };
    let publication = if r.publication {
        let phase = memory::Phase::start("publication");
        let rows = CatalogueSelection {
            handoff: CatalogueHandoff {
                path: &rows_path,
                digest,
            },
            ids,
        };
        let result = publication::build(
            &mut store,
            &r,
            &rows,
            base,
            &water,
            &staging,
            publication::SiteMode::Deferred(rivers),
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false}).into()
    };
    let phase = memory::Phase::start("finalization_release_dataset");
    store.discard_batch_key("region");
    drop(store);
    phase.complete();
    let file = fs::File::create_new(staging.join("handoff.json")).map_err(|e| e.to_string())?;
    let mut writer = std::io::BufWriter::new(file);
    serde_json::to_writer(&mut writer, &(water, publication, import_seconds))
        .map_err(|e| e.to_string())?;
    writer.flush().map_err(|e| e.to_string())
}

fn write_result(
    r: &Request,
    report_hash: &str,
    started: Instant,
    import_seconds: f64,
    water: publication::Publication,
    publication: publication::Publication,
) -> Result<(), String> {
    #[derive(serde::Serialize)]
    struct ResultFields<'a> {
        import_seconds: f64,
        process_id: u32,
        publication: publication::Publication,
        report_sha256: &'a str,
        seconds: f64,
        waterbodies: publication::Publication,
    }
    let result = ResultFields {
        import_seconds,
        process_id: std::process::id(),
        publication,
        report_sha256: report_hash,
        seconds: started.elapsed().as_secs_f64(),
        waterbodies: water,
    };
    // Reuse the recoverable report-temporary prefix for a kill during writing.
    let mut temp = tempfile::Builder::new()
        .prefix(".native-build-report-")
        .tempfile_in(&r.output_path)
        .map_err(|e| e.to_string())?;
    {
        let mut writer = std::io::BufWriter::new(temp.as_file_mut());
        serde_json::to_writer(&mut writer, &result).map_err(|e| e.to_string())?;
        writer.flush().map_err(|e| e.to_string())?;
    }
    temp.flush().map_err(|e| e.to_string())?;
    temp.persist(r.output_path.join(RESULT))
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(all(test, unix))]
mod cached_finalization_tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    #[test]
    fn run_lock_survives_release_outside_output() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap().join("output");
        let key = format!("{:x}", Sha256::digest(root.to_string_lossy().as_bytes()));
        let path = temp
            .path()
            .join(format!("var/locks/.native-run-{key}.lock"));
        let held = lock(&root).unwrap();
        assert!(path.is_file());
        assert!(lock(&root).is_err());
        drop(held);
        assert!(path.is_file());
        assert!(lock(&root).is_ok());
    }

    fn hash(value: &Value) -> String {
        format!("{:x}", Sha256::digest(serde_json::to_vec(value).unwrap()))
    }

    fn fixture() -> (tempfile::TempDir, Value) {
        let root = tempfile::tempdir().unwrap();
        let path = root.path();
        let output = path.join("output");
        fs::create_dir(&output).unwrap();
        drop(cache::initialize(&output, false).unwrap());
        let input = path.join("input.pbf");
        fs::write(&input, "fixture source, intentionally not a PBF").unwrap();
        let library = path.join("runtime.so");
        fs::write(&library, "fixture runtime").unwrap();
        let osmium = path.join("osmium");
        fs::write(
            &osmium,
            format!(
                "#!/bin/sh\n: > '{}'\nexit 1\n",
                path.join("imported").display()
            ),
        )
        .unwrap();
        fs::set_permissions(&osmium, fs::Permissions::from_mode(0o755)).unwrap();
        let defaults: Value =
            serde_json::from_str(include_str!("../native-defaults.json")).unwrap();
        let mut model = defaults["model_configuration"].clone();
        model["features"]["geos_library"] = json!(library);
        model["features"]["geos_version"] = json!("fixture");
        model["branches"]["geos_library"] = json!(library);
        model["branches"]["geos_version"] = json!("fixture");
        model["start"]["geodesic_runtime"]["library"] = json!(library);
        model["start"]["geodesic_runtime"]["version"] = json!("fixture");
        let mut svg = defaults["svg_request"].clone();
        svg["plan_request"]["embedded"] = json!(true);
        let plan = json!({"schema_version":127,"incremental":true,
            "paths":[input],"osmium_command":osmium,"filters":defaults["filters"],
            "casefold":defaults["casefold"],"whitespace":defaults["whitespace"],
            "river_ids":["QTEST"],"model_configuration":model,"svg_request":svg,
            "workers":1,"batch_size":1,"retained_limit_bytes":1048576,
            "file_limit_bytes":1048576,"output_path":output,
            "waterbodies":true,"publication":true});
        let r: Request = serde_json::from_value(plan.clone()).unwrap();
        validate(&r).unwrap();
        let river = output.join("rivers/QTEST");
        fs::create_dir_all(&river).unwrap();
        let mut files = Vec::new();
        for name in ["river.json", "river.geojson", "river.svg"] {
            let p = river.join(name);
            fs::write(&p, name).unwrap();
            files.push(file(&p, &format!("rivers/QTEST/{name}"), r.file_limit_bytes).unwrap());
        }
        let rows = vec![json!({"river_id":"QTEST","status":"ok","files":files})];
        let successful = cache::successful_files(&rows);
        let water_root = output.join("waterbodies");
        fs::create_dir(&water_root).unwrap();
        let water_index = water_root.join("index.json");
        fs::write(&water_index, "{}").unwrap();
        let water = json!({"enabled":true,"cache_status":"published","count":0,
            "files":[file(&water_index,"waterbodies/index.json",r.file_limit_bytes).unwrap()],
            "phase_seconds":{"total":1.0},"plan_estimated_bytes":1});
        let water_signature =
            hash(&json!({"schema_version":2,"base":"fixture","rivers":successful}));
        fs::write(water_root.join(".native-waterbodies-state.json"), json!({
            "schema_version":1,"signature":water_signature,"result_sha256":hash(&water),"result":water}).to_string()).unwrap();
        let site = output.join("site");
        fs::create_dir(&site).unwrap();
        let index = site.join("index.html");
        fs::write(&index, "native site").unwrap();
        let publication = json!({"enabled":true,"cache_status":"published",
            "files":[file(&index,"site/index.html",r.file_limit_bytes).unwrap()],
            "phase_seconds":{"total":1.0},"estimated_plan_bytes":1});
        let publication_signature = hash(&json!({"schema_version":2,"base":"fixture",
            "rivers":successful,"region_bbox":null,"website":null,
            "waterbodies_enabled":true,"waterbody_files":water["files"]}));
        fs::write(
            site.join(".native-publication-state.json"),
            json!({
            "schema_version":1,"signature":publication_signature,
            "result_sha256":hash(&publication),"result":publication})
            .to_string(),
        )
        .unwrap();
        cache::report(
            &output,
            &json!({"schema_version":127,"completed":false,
            "finalization_pending":true,"finalization_signature":"fixture",
            "finalization_input_signature":cache::signature(&r).unwrap(),"runtime":cache::runtime_identity().unwrap(),
            "dataset_counts":{"nodes":0,"ways":0,"relations":0},"rivers":rows}),
        )
        .unwrap();
        let report_hash = cache::digest(&output.join("build-report.json")).unwrap();
        (root, json!({"plan":plan,"report_sha256":report_hash}))
    }

    #[test]
    fn regional_cleanup_requires_complete_selection_and_intact_owned_files() {
        fn prune(r: &Request, report: &Value) -> Result<Value, String> {
            let rows = report["rivers"].as_array().unwrap();
            let ids: Vec<_> = rows
                .iter()
                .map(|row| row["river_id"].as_str().unwrap().to_owned())
                .collect();
            cache::prune(
                r,
                report,
                &ids,
                rows.iter().filter(|row| row["status"] == "ok").count(),
            )
        }
        let (_root, input) = fixture();
        let mut r: Request = serde_json::from_value(input["plan"].clone()).unwrap();
        let rivers = r.output_path.join("rivers");
        for id in [
            "W1", "W2", "W3", "W4", "W5", "W6", "W7", "W9", "W10", "W11", "W12",
        ] {
            let path = rivers.join(id);
            fs::create_dir(&path).unwrap();
            let names: &[&str] = if matches!(id, "W9" | "W10" | "W11") {
                &["river.json.gz"]
            } else {
                &["river.json", "river.geojson", "river.svg"]
            };
            let files: Vec<_> = names
                .iter()
                .map(|name| {
                    fs::write(path.join(name), name).unwrap();
                    file(&path.join(name), &format!("rivers/{id}/{name}"), 1024).unwrap()
                })
                .collect();
            cache::save(
                &path,
                "signature",
                None,
                id,
                &json!({
                    "status":"ok","river_id":id,"facts":{},"qa":{},"files":files
                }),
            )
            .unwrap();
        }
        fs::write(rivers.join("W10/manual"), "keep").unwrap();
        fs::write(rivers.join("W11/river.json.gz"), "modified").unwrap();
        fs::write(rivers.join("W5/manual"), "keep").unwrap();
        fs::write(rivers.join("W6/river.json"), "modified").unwrap();
        std::os::unix::fs::symlink(rivers.join("W5"), rivers.join("W8")).unwrap();
        let report = json!({"completed":true,"publication":{"enabled":true},
            "selection":{"mode":"catalogue","river_ids":["QTEST","W2","W3","W4"],"requested_exclusions":["W7"],
                "skipped":[{"river_id":"W12","reason":"skipped_incomplete_extract"}]},
            "rivers":[{"river_id":"QTEST","status":"ok"},{"river_id":"W2","status":"error"},
                {"river_id":"W3","status":"deferred"},{"river_id":"W4","status":"review_required"}]});
        assert!(prune(&r, &report).unwrap().is_null());
        r.river_ids.clear();
        r.selection = Some(serde_json::from_value(json!({"region_bbox":[1.,2.,3.,4.]})).unwrap());
        assert!(prune(&r, &report).unwrap().is_null());
        r.selection = Some(serde_json::from_value(json!({})).unwrap());
        let mut pending = report.clone();
        pending["completed"] = json!(false);
        assert!(prune(&r, &pending).unwrap().is_null());
        assert!(rivers.join("W1").exists());
        let stats = prune(&r, &report).unwrap();
        assert_eq!(stats["removed"], 2);
        assert_eq!(stats["skipped"], 5);
        assert!(!rivers.join("W9").exists());
        assert!(stats["freed_bytes"].as_u64().unwrap() > 0);
        assert!(!rivers.join("W1").exists());
        for id in [
            "QTEST", "W2", "W3", "W4", "W5", "W6", "W7", "W8", "W10", "W11", "W12",
        ] {
            assert!(rivers.join(id).exists());
        }
        assert_eq!(prune(&r, &report).unwrap()["removed"], 0);
    }

    #[test]
    fn complete_cached_snapshots_skip_the_import_and_keep_the_handoff() {
        let (root, input) = fixture();
        let output = root.path().join("output");
        fs::write(
            output.join("site/catchments-report.json"),
            "official additions",
        )
        .unwrap();
        let expected_hash = input["report_sha256"].clone();
        finalize(input).unwrap();
        assert!(!root.path().join("imported").exists());
        let result: Value =
            serde_json::from_slice(&fs::read(output.join(RESULT)).unwrap()).unwrap();
        assert_eq!(result["report_sha256"], expected_hash);
        assert_eq!(result["import_seconds"], 0.0);
        assert_eq!(result["waterbodies"]["cache_status"], "reused");
        assert_eq!(result["publication"]["cache_status"], "reused");
        assert_eq!(
            cache::digest(&output.join("build-report.json")).unwrap(),
            expected_hash.as_str().unwrap()
        );
    }

    #[test]
    fn changed_worker_is_rejected_during_finalization() {
        let (root, mut input) = fixture();
        let output = root.path().join("output");
        let path = output.join("build-report.json");
        let mut report: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        report["runtime"]["sha256"] = json!("different-worker");
        cache::report(&output, &report).unwrap();
        input["report_sha256"] = json!(cache::digest(&path).unwrap());
        assert!(finalize(input)
            .unwrap_err()
            .contains("input/runtime changed"));
        assert!(!output.join(RESULT).exists());
    }

    #[test]
    fn changed_checkpoint_bytes_are_rejected_before_finalization() {
        for suffix in [b"\n".as_slice(), b"invalid".as_slice()] {
            let (root, input) = fixture();
            let output = root.path().join("output");
            let report_path = output.join("build-report.json");
            let mut report = fs::read(&report_path).unwrap();
            report.extend_from_slice(suffix);
            fs::write(report_path, report).unwrap();
            assert_eq!(
                finalize(input).unwrap_err(),
                "native finalization checkpoint changed"
            );
            assert!(!root.path().join("imported").exists());
            assert!(!output.join(RESULT).exists());
        }
    }

    #[test]
    fn damaged_global_artifacts_fall_back_to_the_import_path() {
        for artifact in [
            "waterbodies/index.json",
            "waterbodies/.native-waterbodies-state.json",
            "site/index.html",
            "site/.native-publication-state.json",
        ] {
            let (root, input) = fixture();
            fs::write(root.path().join("output").join(artifact), "damaged").unwrap();
            assert!(finalize(input).is_err());
            assert!(root.path().join("imported").exists(), "{artifact}");
            assert!(!root.path().join("output").join(RESULT).exists());
        }
    }

    #[test]
    fn changed_inputs_and_river_artifacts_are_rejected_before_cache_reuse() {
        for artifact in ["input.pbf", "output/rivers/QTEST/river.svg"] {
            let (root, input) = fixture();
            fs::write(root.path().join(artifact), "damaged").unwrap();
            assert!(finalize(input).is_err());
            assert!(!root.path().join("imported").exists());
            assert!(!root.path().join("output").join(RESULT).exists());
        }
    }

    #[test]
    fn non_incremental_finalization_keeps_the_import_path() {
        let (root, mut input) = fixture();
        input["plan"]["incremental"] = json!(false);
        assert!(finalize(input).is_err());
        assert!(root.path().join("imported").exists());
    }
}

pub(super) fn model_options() -> batch::Options {
    batch::Options {
        native: true,
        include_graph: false,
        prepare_qa: true,
        prepare_publication: true,
        prepare_geojson: true,
        prepare_metadata: true,
    }
}

#[derive(Deserialize, serde::Serialize)]
struct BatchPlan {
    jobs: Vec<batch::Job>,
    configuration: Value,
    workers: usize,
    limit: usize,
    inputs: BTreeMap<String, Result<batch::InputFile, String>>,
}

pub(super) fn isolated_batch(
    store: &mut Store,
    jobs: Vec<batch::Job>,
    configuration: Value,
    workers: usize,
    work: &std::path::Path,
) -> Result<Value, String> {
    use std::io::{BufWriter, Seek};
    let spool = tempfile::tempdir_in(work).map_err(|e| e.to_string())?;
    let mut inputs = BTreeMap::new();
    let mut input_nodes = 0usize;
    for (i, job) in jobs.iter().enumerate() {
        let path = spool.path().join(i.to_string());
        let mut out = BufWriter::new(fs::File::create(&path).map_err(|e| e.to_string())?);
        let input = if let Some(archive) = &store.archive {
            archive
                .batch_input(&job.river_id, &store.datasets["region"].0)
                .map(|data| (data.node_count(), serde_json::to_writer(&mut out, &data)))
        } else {
            store
                .model_input("region", &job.river_id)
                .map(|data| (data.nodes.len(), serde_json::to_writer(&mut out, &data)))
        };
        let input = match input {
            Ok((nodes, written)) => {
                input_nodes = input_nodes.saturating_add(nodes);
                written.map_err(|e| e.to_string())?;
                out.flush().map_err(|e| e.to_string())?;
                Ok(batch::InputFile { path, nodes })
            }
            Err(message) => Err(message),
        };
        inputs.insert(job.river_id.clone(), input);
    }
    // Keep locality for small batches. Large selections touch many
    // archive records that the child no longer needs after spooling.
    if input_nodes >= 16_384 {
        store.release_archive_pages()?;
    }
    let limit = store
        .limit
        .saturating_sub(store.bytes)
        .saturating_sub(store.dataset_bytes)
        .saturating_sub(store.area_bytes)
        .saturating_sub(store.regional_bytes);
    let plan = BatchPlan {
        jobs,
        configuration,
        workers,
        limit,
        inputs,
    };
    let mut result = tempfile::tempfile_in(work).map_err(|e| e.to_string())?;
    child_output(
        "batch",
        plan,
        result.try_clone().map_err(|e| e.to_string())?.into(),
    )?;
    result.rewind().map_err(|e| e.to_string())?;
    let (batch, values): (Value, BTreeMap<String, (Value, usize)>) =
        serde_json::from_reader(BufReader::new(result))
            .map_err(|e| format!("reading batch result: {e}"))?;
    for (key, (value, _)) in values {
        store.put(key, value)?;
    }
    Ok(batch)
}

fn run_batch(value: Value) -> Result<(), String> {
    let plan: BatchPlan = serde_json::from_value(value).map_err(|e| e.to_string())?;
    let mut store = Store::empty(plan.limit);
    store.batch_inputs = plan.inputs;
    let batch = store.regional_model_batch(
        "region",
        123,
        plan.jobs,
        plan.configuration,
        model_options(),
        plan.workers,
    )?;
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &(batch, store.values)).map_err(|e| e.to_string())?;
    out.flush().map_err(|e| e.to_string())?;
    eprintln!("Rust: isolated batch completed; {}", memory::status());
    Ok(())
}
