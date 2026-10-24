//! Isolated diagnostics using verified artifacts from a completed native build.
use super::*;
use std::io::BufReader;

#[derive(Deserialize)]
struct SourceReport {
    schema_version: u32,
    completed: bool,
    dataset_counts: Value,
    runtime: Value,
    rivers: Vec<SourceRiver>,
    #[serde(default)]
    publication_bbox: Option<[f64; 4]>,
    #[serde(default)]
    selection: Value,
}
#[derive(Deserialize)]
struct SourceRiver {
    river_id: String,
    status: String,
    #[serde(default)]
    files: Vec<Value>,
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

pub(super) fn run(mut r: Request) -> Result<Value, String> {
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
    // Deserialize only the required fields; skip potentially huge QA/batch trees.
    let report: SourceReport = serde_json::from_reader(BufReader::new(
        fs::File::open(&report_path).map_err(|e| e.to_string())?,
    ))
    .map_err(|e| e.to_string())?;
    if report.schema_version != 127 || !report.completed {
        return Err("replay requires a completed schema-127 source report".into());
    }
    r.publication_bbox = report
        .publication_bbox
        .or_else(|| serde_json::from_value(report.selection["region_bbox"].clone()).ok());
    validate(&r)?;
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
    let runtime = cache::runtime_identity()?;
    eprintln!("Rust: runtime {runtime}");
    eprintln!("Rust: diagnostic finalization replay; existing river models are not recomputed");
    let phase = memory::Phase::start("replay_copy");
    cache::directory(&source.join("rivers"))?;
    fs::create_dir(output_path.join("rivers")).map_err(|e| e.to_string())?;
    let mut seen = HashSet::new();
    let mut rows = Vec::new();
    for river in report.rivers {
        if !identity(&river.river_id) || !seen.insert(river.river_id.clone()) {
            return Err("invalid or duplicate replay river identity".into());
        }
        if !matches!(
            river.status.as_str(),
            "ok" | "error" | "deferred" | "review_required"
        ) {
            return Err("invalid replay source status".into());
        }
        if river.status == "ok" {
            if river.files.len() != 3 {
                return Err("invalid replay river file list".into());
            }
            let input = source.join("rivers").join(&river.river_id);
            cache::directory(&input)?;
            let target = output_path.join("rivers").join(&river.river_id);
            fs::create_dir(&target).map_err(|e| e.to_string())?;
            for (name, ack) in ["river.json", "river.geojson", "river.svg"]
                .into_iter()
                .zip(&river.files)
            {
                let input = input.join(name);
                ordinary_file(&input)?;
                if fs::metadata(&input).map_err(|e| e.to_string())?.len() > r.file_limit_bytes {
                    return Err("replay source artifact exceeds file limit".into());
                }
                let target = target.join(name);
                // Independent copies: diagnostics and later edits cannot alter the source.
                fs::copy(&input, &target).map_err(|e| e.to_string())?;
                if file(
                    &target,
                    &format!("rivers/{}/{name}", river.river_id),
                    r.file_limit_bytes,
                )? != *ack
                {
                    return Err(format!(
                        "replay source artifact checksum mismatch: {}",
                        input.display()
                    ));
                }
            }
        }
        rows.push(json!({"river_id":river.river_id,"status":river.status,"files":river.files}));
    }
    phase.complete();
    let input_hashes = r
        .paths
        .iter()
        .map(|p| Ok(json!({"path":p,"sha256":cache::digest(Path::new(p))?})))
        .collect::<Result<Vec<_>, String>>()?;
    let provenance = json!({"source":source,"source_report_sha256":cache::digest(&report_path)?,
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
    let phase = memory::Phase::start("replay_import");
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
    if imported["dataset_counts"] != report.dataset_counts {
        return Err("replay PBF counts differ from the source build; use the original PBF inputs and filters".into());
    }
    phase.complete();
    let water = waterbodies::publish(&store, &r, &rows, &signature, staging.path())?;
    let publication = publication::publish(&store, &r, &rows, &signature, &water, staging.path())?;
    store.discard_batch_key("region");
    let summary = json!({"requested":rows.len(),"rendered":rows.iter().filter(|r|r["status"]=="ok").count(),
        "failed":rows.iter().filter(|r|r["status"]=="error").count()});
    let result = json!({"schema_version":127,"completed":true,"diagnostic_only":true,
        "scope":"finalization replay; existing river artifacts, no model or area recomputation",
        "runtime":runtime,"provenance":provenance,"summary":summary,"waterbodies":water,
        "publication":publication,"dataset_counts":imported["dataset_counts"],"rivers":rows,
        "timings":{"total_seconds":started.elapsed().as_secs_f64()}});
    cache::report(&output_path, &result)?;
    crate::artifact_json::write(
        &output_path.join(".native-finalization-replay.json"),
        "{\"diagnostic_only\":true}\n",
    )?;
    staging.close().map_err(|e| e.to_string())?;
    output.committed = true;
    Ok(result)
}
