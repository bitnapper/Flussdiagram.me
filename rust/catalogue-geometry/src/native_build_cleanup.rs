//! Remove only verified, obsolete river checkpoints after regional publication.
use super::*;

fn checkpoint_bytes(path: &Path, id: &str, limit: u64) -> Option<u64> {
    let saved = state(path, None, id, limit)?;
    let verified = artifacts(path, saved, None, id, limit)?;
    // The state file plus the verified bundle or three classic artifacts.
    // Never delete a directory containing additional files.
    let expected = 1 + verified.row["files"].as_array()?.len();
    let mut count = 0;
    let mut bytes = 0;
    for entry in fs::read_dir(path).ok()? {
        let metadata = entry.ok()?.metadata().ok()?;
        if !metadata.is_file() {
            return None;
        }
        count += 1;
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            if metadata.nlink() == 1 {
                bytes += metadata.blocks() * 512;
            }
        }
        #[cfg(not(unix))]
        {
            bytes += metadata.len();
        }
    }
    (count == expected).then_some(bytes)
}

pub(in super::super) fn prune(
    r: &Request,
    report: &Value,
    ids: &[String],
    successful: usize,
) -> Result<Value, String> {
    if !r.incremental
        || !r.publication
        || r.finalize_from.is_some()
        || !r
            .selection
            .as_ref()
            .is_some_and(|s| s.region_bbox.is_none())
        || report["completed"] != true
        || report["selection"]["mode"] != "catalogue"
        || ids.is_empty()
        || report["publication"]["enabled"] != true
        || successful == 0
    {
        return Ok(Value::Null);
    }
    // Include errors, review-required and deferred rows, even without public files.
    let mut keep: HashSet<_> = ids.iter().map(String::as_str).collect();
    let selected = report["selection"]["river_ids"]
        .as_array()
        .ok_or("missing selected rivers")?;
    if selected.len() != keep.len()
        || !selected
            .iter()
            .all(|id| id.as_str().is_some_and(|id| keep.contains(id)))
    {
        return Err("river selection and results disagree before cleanup".into());
    }
    // A clipped extract must not discard a previously complete checkpoint.
    if let Some(skipped) = report["selection"]["skipped"].as_array() {
        for row in skipped {
            keep.insert(row["river_id"].as_str().ok_or("invalid skipped river")?);
        }
    }
    for id in report["selection"]["requested_exclusions"]
        .as_array()
        .ok_or("missing exclusions")?
    {
        keep.insert(id.as_str().ok_or("invalid excluded river")?);
    }
    if let Some(review) = &r.review {
        keep.extend(review.decisions.keys().map(String::as_str));
    }
    let root = r.output_path.join("rivers");
    directory(&root)?;
    let mut removed = 0;
    let mut freed = 0;
    let mut skipped = 0;
    for entry in fs::read_dir(&root).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let name = entry.file_name();
        let Some(id) = name.to_str() else { continue };
        if !identity(id) || keep.contains(id) {
            continue;
        }
        let path = entry.path();
        let Some(bytes) = checkpoint_bytes(&path, id, r.file_limit_bytes) else {
            skipped += 1;
            continue;
        };
        // Detach atomically so an interrupted removal never leaves a half checkpoint.
        let trash = tempfile::Builder::new()
            .prefix(".flussdiagramme-build-")
            .tempdir_in(&r.output_path)
            .map_err(|e| e.to_string())?;
        fs::rename(&path, trash.path().join(id)).map_err(|e| e.to_string())?;
        trash.close().map_err(|e| e.to_string())?;
        removed += 1;
        freed += bytes;
    }
    Ok(json!({"removed":removed,"freed_bytes":freed,"skipped":skipped}))
}
