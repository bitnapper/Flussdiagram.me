//! Whole-build reuse before importing the PBF. Hashes are streamed, never OSM trees.
use super::*;
use std::io::BufReader;

const RECEIPT: &str = ".native-noop-state.json";

fn content_plan(plan: &Value) -> Result<Value, String> {
    let mut plan = plan.clone();
    let fields = plan.as_object_mut().ok_or("invalid build plan")?;
    fields.remove("incremental");
    // This limits retained intermediate data, not the generated content. In
    // auto mode it changes with available host memory between identical runs.
    // Keep file_limit_bytes: it also constrains which cached files are valid.
    fields.remove("retained_limit_bytes");
    Ok(plan)
}

pub(super) fn input(r: &Request, plan: &Value) -> Result<String, String> {
    let plan = content_plan(plan)?;
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes))
        .transpose()?
        .map(|w| w.signature);
    Ok(format!(
        "{:x}",
        Sha256::digest(
            serde_json::to_vec(
                &json!({"schema":3,"plan":plan,"core":cache::signature(r)?,"web":web})
            )
            .map_err(|e| e.to_string())?
        )
    ))
}

fn tree(root: &Path, path: &Path, hash: &mut Sha256) -> Result<(), String> {
    let metadata = fs::symlink_metadata(path).map_err(|e| e.to_string())?;
    let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
    // The separate official-catchment helper owns these additions. They do not
    // change native models or the generated website snapshot.
    if relative.parent() == Some(Path::new("site"))
        && cache::external_catchment(relative.file_name().unwrap())
    {
        return Ok(());
    }
    let name = relative.to_string_lossy();
    hash.update((name.len() as u64).to_le_bytes());
    hash.update(name.as_bytes());
    if metadata.is_dir() {
        hash.update(b"directory");
        let mut entries = fs::read_dir(path)
            .map_err(|e| e.to_string())?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|e| e.to_string())?;
        entries.sort_by_key(|e| e.file_name());
        for entry in entries {
            tree(root, &entry.path(), hash)?;
        }
    } else if metadata.file_type().is_file() {
        hash.update(b"file");
        hash.update(cache::digest(path)?.as_bytes());
    } else {
        return Err("non-ordinary file in native snapshot".into());
    }
    Ok(())
}

fn outputs(r: &Request) -> Result<String, String> {
    let mut hash = Sha256::new();
    for name in [".native-build.json", "rivers", "waterbodies", "site"] {
        let path = r.output_path.join(name);
        if path.try_exists().map_err(|e| e.to_string())? {
            tree(&r.output_path, &path, &mut hash)?;
        }
    }
    Ok(format!("{:x}", hash.finalize()))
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
    report: &Value,
    before: &str,
    report_digest: &str,
) -> Result<(), String> {
    if !reusable_report(report) {
        return Ok(());
    }
    let after = input(r, plan)?;
    if after != before {
        return Err("build inputs changed during processing".into());
    }
    let review = review_digest(r)?;
    // The model process records this while holding the review lock, including
    // legitimate first-time baselines. External edits must not be blessed here.
    if review != report["review_state_sha256"] {
        return Err("review state changed since model processing".into());
    }
    let value = json!({"schema":3,"input":after,"review":review,"outputs":outputs(r)?,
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

pub(super) fn reuse(r: &Request, input: &str) -> Option<(Value, Value)> {
    if !r.incremental {
        return None;
    }
    let started = Instant::now();
    let path = r.output_path.join(RECEIPT);
    let metadata = fs::symlink_metadata(&path).ok()?;
    if !metadata.file_type().is_file() || metadata.len() > 4096 {
        return None;
    }
    let receipt: Value = serde_json::from_reader(fs::File::open(path).ok()?).ok()?;
    if receipt["schema"] != 3 {
        eprintln!("Rust: whole-build reuse unavailable: receipt version changed");
        return None;
    }
    if receipt["input"] != input {
        eprintln!("Rust: whole-build reuse unavailable: build inputs changed");
        return None;
    }
    if receipt["review"] != review_digest(r).ok()? {
        eprintln!("Rust: whole-build reuse unavailable: review state changed");
        return None;
    }
    eprintln!("Rust: unchanged inputs; verifying native output files before PBF import");
    if receipt["outputs"] != outputs(r).ok()? {
        return None;
    }
    let report_path = r.output_path.join("build-report.json");
    if !fs::symlink_metadata(&report_path)
        .ok()?
        .file_type()
        .is_file()
        || receipt["report"] != cache::digest(&report_path).ok()?
    {
        return None;
    }
    let mut report: Value =
        serde_json::from_reader(BufReader::new(fs::File::open(report_path).ok()?)).ok()?;
    if !reusable_report(&report) {
        return None;
    }
    let rows = report["rivers"].as_array()?;
    let count = rows.iter().filter(|r| r["status"] == "ok").count();
    let errors = rows.iter().filter(|r| r["status"] == "error").count();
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
    for row in report["rivers"].as_array_mut()? {
        row["cache_status"] = json!("reused");
        row["phase_seconds"] = json!({});
        row["seconds"] = json!(0.0);
    }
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
    Some((report, receipt))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn auto_memory_budget_does_not_change_content_identity() {
        let plan = json!({"incremental":false,"retained_limit_bytes":18681u64 * 1024 * 1024,
            "file_limit_bytes":1024,"svg_request":{"stylesheet":"css"},
            "selection":{"all":true},"future_option":true});
        let expected = content_plan(&plan).unwrap();
        let mut changed = plan.clone();
        changed["incremental"] = json!(true);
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
        let mut hash = Sha256::new();
        tree(root, &root.join("site"), &mut hash).unwrap();
        format!("{:x}", hash.finalize())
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
