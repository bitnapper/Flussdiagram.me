//! Whole-build reuse before importing the PBF. Hashes are streamed, never OSM trees.
use super::*;
use std::io::BufReader;

const RECEIPT: &str = ".native-noop-state.json";

pub(super) fn input(r: &Request, plan: &Value) -> Result<String, String> {
    let mut plan = plan.clone();
    plan.as_object_mut()
        .ok_or("invalid build plan")?
        .remove("incremental");
    let review = match &r.review {
        Some(review) if review.state_path.exists() => Some(cache::digest(&review.state_path)?),
        _ => None,
    };
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes))
        .transpose()?
        .map(|w| w.signature);
    Ok(format!("{:x}", Sha256::digest(serde_json::to_vec(
        &json!({"schema":1,"plan":plan,"core":cache::signature(r)?,"review":review,"web":web})
    ).map_err(|e|e.to_string())?)))
}

fn tree(root: &Path, path: &Path, hash: &mut Sha256) -> Result<(), String> {
    let metadata = fs::symlink_metadata(path).map_err(|e| e.to_string())?;
    let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
    // The separate official-catchment helper owns these additions. They do not
    // change native models or the generated website snapshot.
    if relative.parent() == Some(Path::new("site")) {
        let name = relative.file_name().unwrap().to_string_lossy();
        if name == "catchments" || name.starts_with("catchments-") {
            return Ok(());
        }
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

fn successful(report: &Value) -> bool {
    report["completed"] == true
        && report["schema_version"] == 127
        && report["rivers"]
            .as_array()
            .is_some_and(|rows| rows.iter().all(|r| r["status"] == "ok"))
}

pub(super) fn save(r: &Request, plan: &Value, report: &Value, before: &str) -> Result<(), String> {
    if !successful(report) {
        return Ok(());
    }
    let after = input(r, plan)?;
    if after != before {
        return Err("build inputs changed during processing".into());
    }
    let value = json!({"schema":1,"input":after,"outputs":outputs(r)?,
        "report":cache::digest(&r.output_path.join("build-report.json"))?});
    write_receipt(r, &value)
}

fn write_receipt(r: &Request, value: &Value) -> Result<(), String> {
    let mut temp = tempfile::NamedTempFile::new_in(&r.output_path).map_err(|e| e.to_string())?;
    serde_json::to_writer(temp.as_file_mut(), &value).map_err(|e| e.to_string())?;
    temp.persist(r.output_path.join(RECEIPT))
        .map_err(|e| e.to_string())?;
    Ok(())
}

pub(super) fn update_report(r: &Request, mut receipt: Value) -> Result<(), String> {
    receipt["report"] = json!(cache::digest(&r.output_path.join("build-report.json"))?);
    write_receipt(r, &receipt)
}

pub(super) fn reuse(r: &Request, plan: &Value) -> Option<(Value, Value)> {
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
    if receipt["schema"] != 1 || receipt["input"] != input(r, plan).ok()? {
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
    if !successful(&report) {
        return None;
    }
    let count = report["rivers"].as_array()?.len();
    report["cache"] =
        json!({"incremental":true,"reused":count,"rebuilt":0,"whole_build_reused":true});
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
    eprintln!("Rust: unchanged build reused; no PBF import or rendering ({count} rivers)");
    Some((report, receipt))
}

#[cfg(test)]
mod tests {
    use super::*;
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
