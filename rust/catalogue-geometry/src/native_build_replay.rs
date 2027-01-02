//! Isolated diagnostics using verified artifacts from a completed native build.
use super::*;

#[derive(Deserialize)]
struct SourceReport {
    schema_version: u32,
    completed: bool,
    dataset_counts: Value,
    runtime: Value,
    #[serde(default)]
    publication_bbox: Option<[f64; 4]>,
    #[serde(default)]
    selection: Value,
}

// Preserve source order for the report independently of the sorted catalogue.
pub(super) struct Rows {
    writer: publication::ListWriter,
    requested: usize,
    failed: usize,
}

impl Rows {
    fn new(root: &Path) -> Result<Self, String> {
        let file = tempfile::tempfile_in(root).map_err(|e| e.to_string())?;
        Ok(Self {
            writer: publication::ListWriter::with_file(file),
            requested: 0,
            failed: 0,
        })
    }

    pub(super) fn push(
        &mut self,
        row: &impl serde::Serialize,
        status: &str,
    ) -> std::io::Result<()> {
        self.writer.push(row)?;
        self.requested += 1;
        self.failed += usize::from(status == "error");
        Ok(())
    }
}

// Field order matches the original JSON object. The three large lists are
// serialized from anonymous files directly into the atomic report writer.
#[derive(serde::Serialize)]
struct DiagnosticReport {
    completed: bool,
    dataset_counts: Value,
    diagnostic_only: bool,
    provenance: Value,
    publication: publication::Publication,
    rivers: publication::FileList,
    runtime: Value,
    schema_version: u32,
    scope: &'static str,
    summary: Value,
    timings: Value,
    waterbodies: publication::Publication,
}

fn ordinary_file(path: &Path) -> Result<(), String> {
    if !fs::symlink_metadata(path)
        .map_err(|e| e.to_string())?
        .file_type()
        .is_file()
    {
        return Err(format!(
            "replay requires an ordinary file: {}",
            path.display()
        ));
    }
    Ok(())
}

pub(super) fn run(mut r: Request, mut plan: Value) -> Result<BuildOutput, String> {
    if r.incremental
        || r.selection.is_some()
        || r.review.is_some()
        || r.jobs.is_some()
        || !r.river_ids.is_empty()
        || !r.waterbodies
        || !r.publication
        || r.areas
    {
        return Err("finalization replay requires waterbodies/publication, no selection, areas or incremental mode".into());
    }
    let started = Instant::now();
    let source = r
        .finalize_from
        .as_ref()
        .unwrap()
        .canonicalize()
        .map_err(|e| e.to_string())?;
    cache::directory(&source)?;
    let owner = source.join(".native-build.json");
    ordinary_file(&owner)?;
    let owner: Value =
        serde_json::from_reader(fs::File::open(owner).map_err(|e| e.to_string())?.take(4097))
            .map_err(|e| e.to_string())?;
    if owner != json!({"schema_version":1,"kind":"native-river-build"}) {
        return Err("replay source must be a native river build".into());
    }
    let lock_path = source.join(".native-build.lock");
    ordinary_file(&lock_path)?;
    let lock = fs::File::open(lock_path).map_err(|e| e.to_string())?;
    lock.try_lock()
        .map_err(|e| format!("replay source is locked: {e:?}"))?;
    let report_path = source.join("build-report.json");
    ordinary_file(&report_path)?;
    let parent = r
        .output_path
        .parent()
        .ok_or("invalid replay output")?
        .canonicalize()
        .map_err(|e| e.to_string())?;
    let output_path = parent.join(r.output_path.file_name().ok_or("invalid replay output")?);
    if output_path.starts_with(&source) || source.starts_with(&output_path) {
        return Err("replay output must be separate from the source build".into());
    }
    // create_dir rejects existing destinations, including symlinks.
    fs::create_dir(&output_path)
        .map_err(|e| format!("replay needs a new output directory: {e}"))?;
    r.output_path = output_path.clone();
    let mut output = Output {
        path: output_path.clone(),
        committed: false,
    };
    let mut rows = Rows::new(&output_path)?;
    let (report, files, source_digest) =
        processes::read_replay::<SourceReport>(&report_path, &output_path, &mut rows)?;
    if report.schema_version != 127 || !report.completed {
        return Err("replay requires a completed schema-127 source report".into());
    }
    r.publication_bbox = report
        .publication_bbox
        .or_else(|| serde_json::from_value(report.selection["region_bbox"].clone()).ok());
    validate(&r)?;
    let rendered = files.len();
    let failed = rows.failed > 0;
    let summary = json!({"requested":rows.requested,"rendered":rendered,"failed":rows.failed});
    let rivers = rows.writer.finish().map_err(|e| e.to_string())?;
    publication::install_styles(&r)?;
    let runtime = cache::runtime_identity()?;
    eprintln!("Rust: runtime {runtime}");
    eprintln!("Rust: diagnostic finalization replay; existing river models are not recomputed");
    let phase = memory::Phase::start("replay_copy");
    cache::directory(&source.join("rivers"))?;
    fs::create_dir(output_path.join("rivers")).map_err(|e| e.to_string())?;
    files.visit(|id, raw| {
        let files: Vec<Value> = serde_json::from_str(raw.get()).map_err(|e| e.to_string())?;
        if files.len() != r.river_files().len() {
            return Err("invalid replay river file list".into());
        }
        let input = source.join("rivers").join(id);
        cache::directory(&input)?;
        let target = output_path.join("rivers").join(id);
        fs::create_dir(&target).map_err(|e| e.to_string())?;
        for (&name, ack) in r.river_files().iter().zip(&files) {
            let input = input.join(name);
            ordinary_file(&input)?;
            if fs::metadata(&input).map_err(|e| e.to_string())?.len() > r.file_limit_bytes {
                return Err("replay source artifact exceeds file limit".into());
            }
            let target = target.join(name);
            // Independent copies: diagnostics and later edits cannot alter the source.
            fs::copy(&input, &target).map_err(|e| e.to_string())?;
            if file(&target, &format!("rivers/{id}/{name}"), r.file_limit_bytes)? != *ack {
                return Err(format!(
                    "replay source artifact checksum mismatch: {}",
                    input.display()
                ));
            }
        }
        Ok(())
    })?;
    phase.complete();
    let input_hashes = r
        .paths
        .iter()
        .map(|p| Ok(json!({"path":p,"sha256":cache::digest(Path::new(p))?})))
        .collect::<Result<Vec<_>, String>>()?;
    let provenance = json!({"source":source,"source_report_sha256":source_digest,
        "source_runtime":report.runtime,"inputs":input_hashes,
        "input_identity_verified_against_source":false});
    let signature = format!(
        "{:x}",
        Sha256::digest(
            serde_json::to_vec(&json!({"provenance":provenance,"runtime":runtime}))
                .map_err(|e| e.to_string())?
        )
    );
    let staging = tempfile::Builder::new()
        .prefix(".replay-")
        .tempdir_in(&output_path)
        .map_err(|e| e.to_string())?;
    plan["output_path"] = json!(output_path);
    let (water, publication, _) = processes::isolated_catalogue(
        &r,
        plan,
        (rendered, files),
        &signature,
        &report.dataset_counts,
        staging.path(),
        Value::Null,
    )?;
    let result = DiagnosticReport {
        completed: true,
        dataset_counts: report.dataset_counts,
        diagnostic_only: true,
        provenance,
        publication,
        rivers,
        runtime,
        schema_version: 127,
        scope: "finalization replay; existing river artifacts, no model or area recomputation",
        summary,
        timings: json!({"total_seconds":started.elapsed().as_secs_f64()}),
        waterbodies: water,
    };
    cache::report(&output_path, &result)?;
    let file = fs::File::open(output_path.join("build-report.json")).map_err(|e| e.to_string())?;
    crate::artifact_json::write(
        &output_path.join(".native-finalization-replay.json"),
        "{\"diagnostic_only\":true}\n",
    )?;
    staging.close().map_err(|e| e.to_string())?;
    output.committed = true;
    Ok(BuildOutput::File { file, failed })
}

#[test]
fn replay_streams_all_statuses_in_source_order_and_sorts_only_successes() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    let path = root.join("source.json");
    let source = json!({
        "schema_version":127,"completed":true,"dataset_counts":{},"runtime":{},
        "selection":{"region_bbox":[1.,2.,3.,4.],"river_ids":["Q9","Q1"]},
        "rivers":[
            {"river_id":"Q9","status":"ok","files":[{"path":"Ö\n"}],"qa":["ignored"]},
            {"river_id":"R3","status":"error","files":[{"path":"incomplete"}]},
            {"river_id":"W2","status":"review_required"},
            {"river_id":"W3","status":"deferred"},
            {"river_id":"Q1","status":"ok","files":[]}
        ]
    });
    fs::write(&path, source.to_string()).unwrap();
    let mut rows = Rows::new(root).unwrap();
    let (meta, files, digest) =
        processes::read_replay::<SourceReport>(&path, root, &mut rows).unwrap();
    assert_eq!(digest, cache::digest(&path).unwrap());
    assert_eq!(meta.selection, json!({"region_bbox":[1.,2.,3.,4.]}));
    assert_eq!((rows.requested, files.len(), rows.failed), (5, 2, 1));
    assert_eq!(
        serde_json::to_string(&files).unwrap(),
        r#"{"Q1":[],"Q9":[{"path":"Ö\n"}]}"#
    );
    let list = rows.writer.finish().unwrap();
    let expected = json!([
        {"files":[{"path":"Ö\n"}],"river_id":"Q9","status":"ok"},
        {"files":[{"path":"incomplete"}],"river_id":"R3","status":"error"},
        {"files":[],"river_id":"W2","status":"review_required"},
        {"files":[],"river_id":"W3","status":"deferred"},
        {"files":[],"river_id":"Q1","status":"ok"}
    ]);
    assert_eq!(
        serde_json::to_vec(&list).unwrap(),
        serde_json::to_vec(&expected).unwrap()
    );
    assert_eq!(serde_json::to_value(&list).unwrap(), expected);
}
