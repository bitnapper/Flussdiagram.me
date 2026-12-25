//! Lightweight supervisor: model allocations die before finalization starts.
use super::*;
use std::io::{BufReader, Read, Write};
use std::process::{Command, Stdio};

const RESULT: &str = ".native-finalization-result.json";

fn ordinary(path: &Path) -> Result<(), String> {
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

fn read_checkpoint<T: serde::de::DeserializeOwned>(
    path: &Path,
    expected_hash: &str,
) -> Result<T, String> {
    ordinary(path)?;
    let mut reader = BufReader::with_capacity(
        64 * 1024,
        DigestReader {
            source: fs::File::open(path).map_err(|e| e.to_string())?,
            hash: Sha256::new(),
        },
    );
    let parsed = serde_json::from_reader(&mut reader);
    // On a parse error the reader may have stopped early. Finish hashing so
    // changed checkpoints are rejected even when the JSON is malformed.
    if parsed.is_err() {
        std::io::copy(&mut reader, &mut std::io::sink()).map_err(|e| e.to_string())?;
    }
    let actual_hash = format!("{:x}", reader.into_inner().hash.finalize());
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
    let mut child = Command::new(std::env::current_exe().map_err(|e| e.to_string())?)
        .args(["--native-build-stage", stage])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| e.to_string())?;
    eprintln!("Rust: isolated {stage} process started; pid={}", child.id());
    let written = serde_json::to_writer(child.stdin.take().ok_or("missing stage input")?, input);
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
pub(crate) fn run(plan: Value) -> Result<Value, String> {
    let r: Request = serde_json::from_value(plan.clone()).map_err(|e| e.to_string())?;
    validate(&r)?;
    // Replay validates source/destination before touching either tree and has
    // its own source lock plus exclusive destination creation.
    if r.finalize_from.is_some() {
        return super::run(r);
    }
    let _run_lock = lock(&r.output_path)?;
    if !(r.waterbodies || r.publication) {
        return super::run(r);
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
        let input = noop::input(&r, &plan).ok();
        if let Some((report, receipt)) = input.as_deref().and_then(|input| noop::reuse(&r, input)) {
            let report_digest = cache::report_with_digest(&r.output_path, &report)?;
            noop::update_report(&r, receipt, &report_digest)?;
            return Ok(report);
        }
        input
    } else {
        noop::input(&r, &plan).ok()
    };
    child("models", &plan)?;
    let report_path = r.output_path.join("build-report.json");
    ordinary(&report_path)?;
    let checkpoint_hash = cache::digest(&report_path)?;
    child(
        "finalize",
        &json!({"plan":&plan,"report_sha256":checkpoint_hash}),
    )?;
    // Read the large QA/report tree only after BOTH memory-heavy children exit.
    let _output_lock = cache::initialize(&r.output_path, true)?;
    let phase = memory::Phase::start("build_report");
    let result_path = r.output_path.join(RESULT);
    ordinary(&result_path)?;
    let mut result: Value = serde_json::from_reader(BufReader::new(
        fs::File::open(&result_path).map_err(|e| e.to_string())?,
    ))
    .map_err(|e| e.to_string())?;
    if result["report_sha256"] != checkpoint_hash {
        return Err("native finalization result does not match checkpoint".into());
    }
    let mut report: Value = read_checkpoint(&report_path, &checkpoint_hash)?;
    report["waterbodies"] = result["waterbodies"].take();
    report["publication"] = result["publication"].take();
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
    let cleanup = cache::prune(&r, &report)?;
    if !cleanup.is_null() {
        report["cleanup"] = cleanup;
    }
    // A failed receipt write must not turn a completed build into a failure.
    if let Some(before) = reuse_input {
        let report_digest = cache::report_with_digest(&r.output_path, &report)?;
        let saved = (|| {
            let _review_lock = r.review.as_ref().map(review::State::open).transpose()?;
            noop::save(&r, &plan, &report, &before, &report_digest)
        })();
        if let Err(error) = saved {
            eprintln!("Rust: early reuse checkpoint unavailable: {error}");
        }
    } else {
        cache::report(&r.output_path, &report)?;
    }
    phase.complete();
    Ok(report)
}

#[derive(Deserialize)]
struct Checkpoint {
    schema_version: u32,
    completed: bool,
    finalization_pending: bool,
    finalization_signature: String,
    finalization_input_signature: String,
    dataset_counts: Value,
    rivers: Vec<River>,
}
#[derive(Deserialize)]
struct River {
    river_id: String,
    status: String,
    #[serde(default)]
    files: Vec<Value>,
}
pub(crate) fn stage(stage: &str, value: Value) -> Result<(), String> {
    match stage {
        "models" => {
            let r: Request = serde_json::from_value(value).map_err(|e| e.to_string())?;
            if r.finalize_from.is_some() {
                return Err("replay cannot be a model stage".into());
            }
            super::run_stage(r, true)?;
            Ok(())
        }
        "finalize" => finalize(value),
        _ => Err("invalid native build stage".into()),
    }
}
fn finalize(mut value: Value) -> Result<(), String> {
    let r: Request = serde_json::from_value(value["plan"].take()).map_err(|e| e.to_string())?;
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
    let checkpoint: Checkpoint = read_checkpoint(&report_path, report_hash)?;
    if checkpoint.schema_version != 127 || checkpoint.completed || !checkpoint.finalization_pending
    {
        return Err("native finalization requires a pending model checkpoint".into());
    }
    if cache::signature(&r)? != checkpoint.finalization_input_signature {
        return Err("native finalization input/runtime changed since model processing".into());
    }
    let mut rows = Vec::new();
    let mut seen = HashSet::new();
    for river in checkpoint.rivers {
        if !identity(&river.river_id)
            || !seen.insert(river.river_id.clone())
            || !matches!(
                river.status.as_str(),
                "ok" | "error" | "deferred" | "review_required"
            )
        {
            return Err("invalid finalization river identity/status".into());
        }
        if river.status == "ok" {
            if river.files.len() != 3 {
                return Err("invalid finalization file list".into());
            }
            let root = r.output_path.join("rivers").join(&river.river_id);
            cache::directory(&root)?;
            for (name, ack) in ["river.json", "river.geojson", "river.svg"]
                .into_iter()
                .zip(&river.files)
            {
                let path = root.join(name);
                ordinary(&path)?;
                if file(
                    &path,
                    &format!("rivers/{}/{name}", river.river_id),
                    r.file_limit_bytes,
                )? != *ack
                {
                    return Err(format!(
                        "finalization artifact checksum mismatch: {}",
                        path.display()
                    ));
                }
            }
        }
        rows.push(json!({"river_id":river.river_id,"status":river.status,"files":river.files}));
    }
    if r.incremental && r.waterbodies && r.publication {
        if let Some(water) = waterbodies::cached(&r, &rows, &checkpoint.finalization_signature) {
            if let Some(publication) =
                publication::cached(&r, &rows, &checkpoint.finalization_signature, &water)?
            {
                eprintln!("Rust: finalization snapshots reused; PBF import skipped");
                return write_result(&r, report_hash, started, 0.0, water, publication);
            }
        }
    }
    let phase = memory::Phase::start("finalization_import");
    let import_started = Instant::now();
    let mut store = Store::empty(r.retained_limit_bytes);
    let imported = store.import_pbf(
        "region".into(),
        r.paths.clone(),
        r.osmium_command.clone(),
        r.filters.clone(),
        PbfImportOptions {
            casefold: r.casefold.clone(),
            whitespace: r.whitespace.clone(),
            preserve_tag_order: true,
        },
    )?;
    let import_seconds = import_started.elapsed().as_secs_f64();
    if imported["dataset_counts"] != checkpoint.dataset_counts {
        return Err("finalization dataset counts changed".into());
    }
    phase.complete();
    let staging = tempfile::Builder::new()
        .prefix(".flussdiagramme-build-")
        .tempdir_in(&r.output_path)
        .map_err(|e| e.to_string())?;
    let water = if r.waterbodies {
        let phase = memory::Phase::start("waterbodies");
        let result = waterbodies::publish(
            &store,
            &r,
            &rows,
            &checkpoint.finalization_signature,
            staging.path(),
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false})
    };
    let publication = if r.publication {
        let phase = memory::Phase::start("publication");
        let result = publication::publish(
            &store,
            &r,
            &rows,
            &checkpoint.finalization_signature,
            &water,
            staging.path(),
        )?;
        phase.complete();
        result
    } else {
        json!({"enabled":false})
    };
    let phase = memory::Phase::start("finalization_release_dataset");
    store.discard_batch_key("region");
    drop(store);
    phase.complete();
    staging.close().map_err(|e| e.to_string())?;
    write_result(&r, report_hash, started, import_seconds, water, publication)
}

fn write_result(
    r: &Request,
    report_hash: &str,
    started: Instant,
    import_seconds: f64,
    water: Value,
    publication: Value,
) -> Result<(), String> {
    let result = json!({"report_sha256":report_hash,"process_id":std::process::id(),
        "seconds":started.elapsed().as_secs_f64(),"import_seconds":import_seconds,
        "waterbodies":water,"publication":publication});
    // Reuse the recoverable report-temporary prefix for a kill during writing.
    let mut temp = tempfile::Builder::new()
        .prefix(".native-build-report-")
        .tempfile_in(&r.output_path)
        .map_err(|e| e.to_string())?;
    serde_json::to_writer(temp.as_file_mut(), &result).map_err(|e| e.to_string())?;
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
            "finalization_input_signature":cache::signature(&r).unwrap(),
            "dataset_counts":{"nodes":0,"ways":0,"relations":0},"rivers":rows}),
        )
        .unwrap();
        let report_hash = cache::digest(&output.join("build-report.json")).unwrap();
        (root, json!({"plan":plan,"report_sha256":report_hash}))
    }

    #[test]
    fn regional_cleanup_requires_complete_selection_and_intact_owned_files() {
        let (_root, input) = fixture();
        let mut r: Request = serde_json::from_value(input["plan"].clone()).unwrap();
        let rivers = r.output_path.join("rivers");
        for id in ["W1", "W2", "W3", "W4", "W5", "W6", "W7"] {
            let path = rivers.join(id);
            fs::create_dir(&path).unwrap();
            let files: Vec<_> = ["river.json", "river.geojson", "river.svg"]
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
        fs::write(rivers.join("W5/manual"), "keep").unwrap();
        fs::write(rivers.join("W6/river.json"), "modified").unwrap();
        std::os::unix::fs::symlink(rivers.join("W5"), rivers.join("W8")).unwrap();
        let report = json!({"completed":true,"publication":{"enabled":true},
            "selection":{"mode":"catalogue","river_ids":["QTEST","W2","W3","W4"],"requested_exclusions":["W7"]},
            "rivers":[{"river_id":"QTEST","status":"ok"},{"river_id":"W2","status":"error"},
                {"river_id":"W3","status":"deferred"},{"river_id":"W4","status":"review_required"}]});
        assert!(cache::prune(&r, &report).unwrap().is_null());
        r.river_ids.clear();
        r.selection = Some(serde_json::from_value(json!({"region_bbox":[1.,2.,3.,4.]})).unwrap());
        assert!(cache::prune(&r, &report).unwrap().is_null());
        r.selection = Some(serde_json::from_value(json!({})).unwrap());
        let mut pending = report.clone();
        pending["completed"] = json!(false);
        assert!(cache::prune(&r, &pending).unwrap().is_null());
        assert!(rivers.join("W1").exists());
        let stats = cache::prune(&r, &report).unwrap();
        assert_eq!(stats["removed"], 1);
        assert_eq!(stats["skipped"], 3);
        assert!(stats["freed_bytes"].as_u64().unwrap() > 0);
        assert!(!rivers.join("W1").exists());
        for id in ["QTEST", "W2", "W3", "W4", "W5", "W6", "W7", "W8"] {
            assert!(rivers.join(id).exists());
        }
        assert_eq!(cache::prune(&r, &report).unwrap()["removed"], 0);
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
