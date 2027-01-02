//! One content-bound standing-water snapshot, derived from successful river files.
use super::publication::{Limits, Publication};
use super::*;
use crate::artifact_json::{encode, named_raw};
use std::io::{BufRead, BufReader, BufWriter, Seek, Write};

const BACKUP: &str = ".native-waterbodies-backup";
const STATE: &str = ".native-waterbodies-state.json";

fn plan_bytes(
    findings: usize,
    largest: usize,
    count: usize,
    geometry: Option<usize>,
) -> Option<usize> {
    // Two slots per root entry cover Vec growth. The publication list is
    // spooled with a 256 KiB buffer and only one group of acknowledgements.
    let slot = std::mem::size_of::<(directory::Name, fs::FileType)>();
    let metadata = count
        .checked_add(1)?
        .checked_mul(2 * slot)?
        .checked_add(256 * 1024 + 8192)?;
    findings
        .checked_add(largest)?
        .checked_mul(16)?
        .checked_add(metadata)?
        .checked_add(geometry?)
}

#[test]
fn streamed_plan_accounts_for_retained_metadata_and_rejects_overflow() {
    let fixed = plan_bytes(0, 0, 0, Some(0)).unwrap();
    assert!(fixed >= 256 * 1024);
    assert_eq!(plan_bytes(5, 10, 0, Some(13)), Some(fixed + 15 * 16 + 13));
    let large = plan_bytes(0, 0, 230_000, Some(0)).unwrap();
    assert!(large > fixed && large < 32 * 1024 * 1024);
    assert_eq!(plan_bytes(0, usize::MAX, 1, Some(0)), None);
    assert_eq!(plan_bytes(0, 0, usize::MAX, Some(0)), None);
    assert_eq!(plan_bytes(1, 0, 0, None), None);
}

fn hash(value: &impl serde::Serialize) -> String {
    let mut digest = Sha256::new();
    serde_json::to_writer(&mut digest, value).expect("serializable waterbody signature");
    format!("{:x}", digest.finalize())
}

// Field order matches the sorted JSON object used by existing snapshots.
#[derive(serde::Serialize)]
struct Signature<'a, T> {
    base: &'a str,
    rivers: &'a BTreeMap<String, T>,
    schema_version: u32,
}

pub(super) fn recover(root: &Path) -> Result<(), String> {
    recover_named(root, "waterbodies", BACKUP)
}
pub(super) fn recover_named(root: &Path, name: &str, backup_name: &str) -> Result<(), String> {
    let target = root.join(name);
    let backup = root.join(backup_name);
    if fs::symlink_metadata(&target).is_ok() {
        cache::directory(&target)?;
    }
    if fs::symlink_metadata(&backup).is_ok() {
        cache::directory(&backup)?;
        if target.exists() {
            fs::remove_dir_all(backup).map_err(|e| e.to_string())?;
        } else {
            fs::rename(backup, target).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}
fn install(root: &Path, staged: &Path) -> Result<(), String> {
    install_named(root, staged, "waterbodies", BACKUP)
}
pub(super) fn install_named(
    root: &Path,
    staged: &Path,
    name: &str,
    backup_name: &str,
) -> Result<(), String> {
    let target = root.join(name);
    let backup = root.join(backup_name);
    let existing = fs::symlink_metadata(&target).is_ok();
    if existing {
        cache::directory(&target)?;
        fs::rename(&target, &backup).map_err(|e| e.to_string())?;
    }
    if let Err(error) = fs::rename(staged, target) {
        if existing {
            fs::rename(&backup, root.join(name)).map_err(|e| e.to_string())?;
        }
        return Err(error.to_string());
    }
    if existing {
        let _ = fs::remove_dir_all(backup);
    }
    Ok(())
}

fn object(v: &Value, keys: &[&str]) -> String {
    named_raw(keys.iter().map(|k| (*k, encode(&v[*k]))))
}
fn array(values: impl IntoIterator<Item = String>) -> String {
    format!("[{}]", values.into_iter().collect::<Vec<_>>().join(","))
}
// The existing Python adapter restores public field/tag order after JSON RPC.
// Do the same from the immutable source, without copying records through Python.
fn record_json(data: &crate::pbf::Imported, record: &Value) -> Result<String, String> {
    let orders = data
        .tag_orders
        .as_ref()
        .ok_or("missing waterbody tag order")?;
    let model = &record["model"];
    let mut objects = Vec::new();
    for o in model["metadata"]["osm_objects"]
        .as_array()
        .ok_or("invalid waterbody objects")?
    {
        let id = o["osm_id"].as_i64().ok_or("invalid waterbody OSM ID")?;
        let (tags, keys) = match o["object_type"].as_str() {
            Some("way") => (data.ways[&id].tags.as_ref(), orders.ways.get(&id)),
            Some("relation") => (&data.relations[&id].tags, orders.relations.get(&id)),
            _ => return Err("invalid waterbody object type".into()),
        };
        let keys: Vec<_> = keys
            .map(|v| v.iter().map(String::as_str).collect())
            .unwrap_or_else(|| tags.keys().map(|k| k.as_str()).collect());
        let tags = named_raw(keys.into_iter().map(|k| (k, encode(&json!(tags[k])))));
        objects.push(named_raw([
            ("object_type", encode(&o["object_type"])),
            ("osm_id", encode(&o["osm_id"])),
            ("tags", tags),
            ("roles", encode(&o["roles"])),
        ]));
    }
    let connections = array(
        model["connections"]
            .as_array()
            .ok_or("invalid waterbody connections")?
            .iter()
            .map(|c| object(c, &["river_id", "name"])),
    );
    let model = named_raw([
        ("entity_kind", encode(&model["entity_kind"])),
        ("river_id", encode(&model["river_id"])),
        ("wikidata_id", encode(&model["wikidata_id"])),
        ("name", encode(&model["name"])),
        ("waterbody_kind", encode(&model["waterbody_kind"])),
        ("area_m2", encode(&model["area_m2"])),
        ("perimeter_m", encode(&model["perimeter_m"])),
        ("connections", connections),
        ("metadata", named_raw([("osm_objects", array(objects))])),
        ("events", "[]".into()),
        ("branches", "[]".into()),
        ("passages", "[]".into()),
        ("source_branches", "[]".into()),
    ]);
    let f = &record["feature"];
    let feature = named_raw([
        ("type", encode(&f["type"])),
        ("id", encode(&f["id"])),
        ("bbox", encode(&f["bbox"])),
        ("geometry", object(&f["geometry"], &["type", "coordinates"])),
        (
            "properties",
            object(
                &f["properties"],
                &[
                    "entity_kind",
                    "feature_type",
                    "river_id",
                    "wikidata_id",
                    "name",
                    "diagram_available",
                    "detail_available",
                    "geometry_complete",
                    "waterway_types",
                    "osm_relation_ids",
                    "osm_way_ids",
                ],
            ),
        ),
    ]);
    let geojson = named_raw([
        ("type", "\"FeatureCollection\"".into()),
        ("schema_version", "2".into()),
        ("bbox", encode(&f["bbox"])),
        ("features", array([feature.clone()])),
    ]);
    Ok(named_raw([
        ("model", model),
        ("feature", feature),
        ("geojson", geojson),
    ]))
}

#[cfg(test)]
fn snapshot_files(root: &Path, limits: Limits) -> Result<Vec<Value>, String> {
    let mut out = Vec::new();
    visit_files(root, limits, &mut |v| {
        out.push(v);
        Ok(())
    })?;
    Ok(out)
}

fn visit_files(
    root: &Path,
    limits: Limits,
    emit: &mut dyn FnMut(Value) -> Result<(), String>,
) -> Result<(), String> {
    // Path ordering compares components. Sorting one directory at a time
    // preserves the original order without keeping all descendant paths.
    let mut check = |p: PathBuf| {
        let relative = p.strip_prefix(root).map_err(|e| e.to_string())?;
        // Only the root index combines all waterbodies.
        let limit = if relative == Path::new("index.json") {
            limits.publication
        } else {
            limits.file
        };
        emit(file(
            &p,
            &format!("waterbodies/{}", relative.to_string_lossy()),
            limit,
        )?)
    };
    for (name, kind) in directory::entries(root, |name| name == STATE)? {
        let path = root.join(name.as_os_str());
        if kind.is_dir() {
            for (child, kind) in directory::entries(&path, |_| false)? {
                if !kind.is_file() {
                    return Err("invalid standing-water snapshot member".into());
                }
                check(path.join(child.as_os_str()))?;
            }
        } else if kind.is_file() {
            check(path)?;
        } else {
            return Err("invalid standing-water snapshot entry".into());
        }
    }
    Ok(())
}

fn reused(root: &Path, signature: &str, limits: Limits) -> Option<Publication> {
    let root = root.join("waterbodies");
    cache::directory(&root).ok()?;
    Publication::verified(
        &root.join(STATE),
        signature,
        limits.file.saturating_add(65536),
        |emit| visit_files(&root, limits, emit),
        "plan_estimated_bytes",
    )
}

pub(super) fn cached(
    r: &Request,
    rows: &BTreeMap<String, impl serde::Serialize>,
    base: &str,
) -> Option<Publication> {
    if !r.incremental {
        return None;
    }
    let signature = signature(base, rows);
    reused(&r.output_path, &signature, r.into())
}

pub(super) fn signature(base: &str, rivers: &BTreeMap<String, impl serde::Serialize>) -> String {
    hash(&Signature {
        base,
        rivers,
        schema_version: 2,
    })
}

pub(super) fn publish(
    store: &mut Store,
    r: &Request,
    ids: Vec<String>,
    signature: String,
    staging: &Path,
    release_region: bool,
    groups: Option<&crate::raw::SavedGroups>,
) -> Result<Publication, String> {
    if r.incremental {
        if let Some(result) = reused(&r.output_path, &signature, r.into()) {
            if release_region {
                store.discard_batch_key("region");
            }
            return Ok(result);
        }
    }
    let started = Instant::now();
    let data = &store.datasets["region"].0;
    let features = &r.model_configuration["features"];
    let phase = memory::Phase::start("waterbody_plan");
    let mut fallback = crate::connected_waterbodies::CompactGeometry::new(staging)?;
    let mut records = BufWriter::new(tempfile::tempfile_in(staging).map_err(|e| e.to_string())?);
    let mut water_features =
        BufWriter::new(tempfile::tempfile_in(staging).map_err(|e| e.to_string())?);
    let mut count = 0usize;
    let mut largest_record = 0;
    let mut emit = |record: &Value| -> Result<(), String> {
        if count > 0 {
            water_features.write_all(b",").map_err(|e| e.to_string())?;
        }
        let line = record_json(data, record)?;
        largest_record = largest_record.max(line.len());
        serde_json::to_writer(&mut water_features, &record["feature"])
            .map_err(|e| e.to_string())?;
        writeln!(records, "{line}").map_err(|e| e.to_string())?;
        count += 1;
        Ok(())
    };
    let mut prepared = if ids.is_empty() {
        json!({"records":[],"findings":[],"fallback":{}})
    } else {
        let request = json!({"schema_version":109,"mode":"prepare","diagnostics":true,
            "geos_library":features["geos_library"],"geos_version":features["geos_version"],
            "geodesic_runtime":r.model_configuration["start"]["geodesic_runtime"],
            "sum_mode":r.model_configuration["start"]["sum_mode"],"catalogue":null,"successful_ids":ids});
        crate::connected_waterbodies::prepare_native(
            data,
            groups,
            request,
            &mut fallback,
            &mut emit,
        )?
    };
    phase.complete();
    // Only one waterbody and its connections are live at once. Findings
    // and the sorted directory names still grow with the region.
    let mut bytes = SerializedBytes::default();
    serde_json::to_writer(&mut bytes, &prepared).map_err(|e| e.to_string())?;
    let estimate = plan_bytes(bytes.0, largest_record, count, fallback.working_bytes())
        .ok_or("standing-water plan estimate overflow")?;
    let held = store
        .bytes
        .saturating_add(store.dataset_bytes)
        .saturating_add(store.regional_bytes)
        .saturating_add(store.area_bytes);
    if estimate > r.retained_limit_bytes.saturating_sub(held) {
        return Err("retained standing-water plan byte estimate limit exceeded".into());
    }
    if release_region {
        store.discard_batch_key("region");
        memory::release_unused("waterbody_plan");
    }
    let publication = staging.join("standing-water-publication");
    fs::create_dir(&publication).map_err(|e| e.to_string())?;
    let phase = memory::Phase::start("waterbody_artifacts");
    let encode_phase = memory::Phase::start("waterbody_encode");
    let mut records = records.into_inner().map_err(|e| e.to_string())?;
    records.rewind().map_err(|e| e.to_string())?;
    let mut records = BufReader::new(records).lines();
    let mut water_features = water_features.into_inner().map_err(|e| e.to_string())?;
    water_features.rewind().map_err(|e| e.to_string())?;
    let findings = prepared["findings"].take();
    drop(prepared);
    encode_phase.complete();
    let publish_phase = memory::Phase::start("waterbody_publish");
    let request = json!({"schema_version":111,"diagnostics":true,"prepared_json":"{}",
        "catalogue_json":"{\"features\":[]}","manifest_json":"{\"rivers\":[]}",
        "source_root":r.output_path,"staging_root":publication,"input_limit_bytes":r.file_limit_bytes,
        "output_limit_bytes":r.file_limit_bytes,"standalone_svg":false,
        "geos_library":features["geos_library"],"geos_version":features["geos_version"]});
    let index_path = staging.join("waterbody-index.json");
    let mut index = WaterIndex::new(&index_path, r.file_limit_bytes)?;
    let expected = crate::waterbody_publication::publish(
        request,
        count,
        &fallback,
        crate::waterbody_publication::NativeOptions {
            shared_styles: r.website.is_some(),
            browser: r.browser(),
            incremental: r.incremental,
        },
        || {
            records
                .next()
                .ok_or("missing waterbody record")?
                .map_err(|e| e.to_string())
        },
        |entry| index.push(entry),
    )?;
    drop(records);
    drop(fallback);
    publish_phase.complete();
    phase.complete();
    let phase = memory::Phase::start("waterbody_install");
    let snapshot = publication.join("result/waterbodies");
    if !snapshot.exists() {
        fs::create_dir(&snapshot).map_err(|e| e.to_string())?;
    }
    index.finish(&mut water_features, &findings, &ids)?;
    drop(water_features);
    fs::rename(index_path, snapshot.join("index.json")).map_err(|e| e.to_string())?;
    let mut result = json!({"enabled":true,"cache_status":"published","count":count,
        "plan_estimated_bytes":estimate,"phase_seconds":{"total":started.elapsed().as_secs_f64()}});
    result["geometry_findings"] = findings;
    let result = capture_verified(result, &snapshot, r.into(), expected)?;
    result.save(&snapshot.join(STATE), &signature)?;
    install(&r.output_path, &snapshot)?;
    phase.complete();
    Ok(result)
}

fn capture_verified(
    result: Value,
    snapshot: &Path,
    limits: Limits,
    expected: [u8; 32],
) -> Result<Publication, String> {
    let mut actual = crate::waterbody_publication::FileDigest::default();
    let mut has_index = false;
    let publication = Publication::capture(result, |emit| {
        visit_files(snapshot, limits, &mut |ack| {
            // The aggregate index is created separately after the detail writer exits.
            if ack["path"] == "waterbodies/index.json" {
                has_index = true;
            } else {
                actual.push(&ack)?;
            }
            emit(ack)
        })
    })?;
    if !has_index || actual.finish() != expected {
        return Err("standing-water publication hash mismatch".into());
    }
    Ok(publication)
}

// Keep the index private until the publisher and all artifact checks succeed.
struct WaterIndex {
    out: BufWriter<fs::File>,
    remaining: u64,
    seen: bool,
    first: bool,
}

impl WaterIndex {
    fn new(path: &Path, limit: u64) -> Result<Self, String> {
        // Preserve the publisher's previous byte limit, including its envelope,
        // commas and trailing newline, even though no manifest file is needed.
        let remaining = limit
            .checked_sub(b"{\"rivers\":[]}\n".len() as u64)
            .ok_or("publication output byte limit exceeded")?;
        let mut out = BufWriter::new(fs::File::create_new(path).map_err(|e| e.to_string())?);
        out.write_all(br#"{"entries":["#)
            .map_err(|e| e.to_string())?;
        Ok(Self {
            out,
            remaining,
            seen: false,
            first: true,
        })
    }

    fn push(&mut self, encoded: &str) -> Result<(), String> {
        self.remaining = self
            .remaining
            .checked_sub(encoded.len() as u64 + u64::from(self.seen))
            .ok_or("publication output byte limit exceeded")?;
        self.seen = true;
        // Match the sorted keys and numeric encoding of the previous Value index.
        let entry: Value = serde_json::from_str(encoded).map_err(|e| e.to_string())?;
        if entry["entity_kind"] == "waterbody" {
            if !self.first {
                self.out.write_all(b",").map_err(|e| e.to_string())?;
            }
            serde_json::to_writer(&mut self.out, &entry).map_err(|e| e.to_string())?;
            self.first = false;
        }
        Ok(())
    }

    fn finish(
        self,
        features: &mut fs::File,
        findings: &Value,
        ids: &[String],
    ) -> Result<(), String> {
        let mut out = self.out;
        out.write_all(br#"],"features":["#)
            .map_err(|e| e.to_string())?;
        std::io::copy(features, &mut out).map_err(|e| e.to_string())?;
        out.write_all(br#"],"geometry_findings":"#)
            .map_err(|e| e.to_string())?;
        serde_json::to_writer(&mut out, findings).map_err(|e| e.to_string())?;
        out.write_all(br#","schema_version":1,"successful_river_ids":"#)
            .map_err(|e| e.to_string())?;
        serde_json::to_writer(&mut out, ids).map_err(|e| e.to_string())?;
        out.write_all(b"}")
            .and_then(|_| out.flush())
            .map_err(|e| e.to_string())
    }
}

#[test]
fn streamed_index_preserves_bytes_and_counts_filtered_entries_towards_limit() {
    let dir = tempfile::tempdir().unwrap();
    let entries = [
        r#"{"entity_kind":"river"}"#,
        r#"{"name":"Mühle","entity_kind":"waterbody"}"#,
        r#"{"id":2,"entity_kind":"waterbody"}"#,
    ];
    let limit = format!("{{\"rivers\":[{}]}}\n", entries.join(",")).len() as u64;
    let mut exact = WaterIndex::new(&dir.path().join("exact"), limit).unwrap();
    let mut short = WaterIndex::new(&dir.path().join("short"), limit - 1).unwrap();
    for entry in entries {
        exact.push(entry).unwrap();
    }
    short.push(entries[0]).unwrap();
    short.push(entries[1]).unwrap();
    assert!(short.push(entries[2]).unwrap_err().contains("byte limit"));
    let features = dir.path().join("features");
    fs::write(&features, b"1,2").unwrap();
    exact
        .finish(
            &mut fs::File::open(features).unwrap(),
            &json!([3]),
            &["Q1".into()],
        )
        .unwrap();
    let expected = json!({"entries":[{"entity_kind":"waterbody","name":"Mühle"},{"entity_kind":"waterbody","id":2}],"features":[1,2],"geometry_findings":[3],"schema_version":1,"successful_river_ids":["Q1"]});
    assert_eq!(
        fs::read(dir.path().join("exact")).unwrap(),
        serde_json::to_vec(&expected).unwrap()
    );
}

#[test]
fn streamed_index_handles_empty_manifest_and_rejects_malformed_entries() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("index");
    let limit = b"{\"rivers\":[]}\n".len() as u64;
    assert!(WaterIndex::new(&path, limit - 1).is_err());
    let index = WaterIndex::new(&path, limit).unwrap();
    index
        .finish(&mut tempfile::tempfile().unwrap(), &json!([]), &[])
        .unwrap();
    assert_eq!(
        fs::read_to_string(path).unwrap(),
        r#"{"entries":[],"features":[],"geometry_findings":[],"schema_version":1,"successful_river_ids":[]}"#
    );
    assert!(WaterIndex::new(&dir.path().join("bad"), 100)
        .unwrap()
        .push("{")
        .is_err());
}

#[test]
fn aggregate_water_index_uses_publication_budget_only_at_root() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    let limits = Limits {
        file: 4,
        publication: 8,
    };
    fs::write(root.join("index.json"), b"12345678").unwrap();
    assert_eq!(snapshot_files(root, limits).unwrap()[0]["bytes"], 8);
    fs::write(root.join("index.json"), b"1234567890").unwrap();
    let err = snapshot_files(root, limits).unwrap_err();
    assert!(err.contains("waterbodies/index.json") && err.contains("10 bytes, limit 8 bytes"));
    fs::write(root.join("index.json"), b"").unwrap();
    assert!(snapshot_files(root, limits)
        .unwrap_err()
        .contains("output is empty"));
    fs::write(root.join("index.json"), b"12345678").unwrap();
    fs::create_dir(root.join("W1")).unwrap();
    fs::write(root.join("W1/index.json"), b"12345").unwrap();
    let err = snapshot_files(root, limits).unwrap_err();
    assert!(err.contains("waterbodies/W1/index.json") && err.contains("limit 4 bytes"));
}

#[test]
fn streamed_waterbody_cache_preserves_order_and_checks_each_file() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("waterbodies");
    fs::create_dir_all(root.join("W1")).unwrap();
    let limits = Limits {
        file: 4096,
        publication: 8192,
    };
    let names = [
        "W1/a",
        "W1/long-waterbody-filename.json",
        "W1/z",
        "W10",
        "index.json",
    ];
    for name in names.iter().rev() {
        fs::write(root.join(name), name).unwrap();
    }
    let expected: Vec<_> = names
        .iter()
        .map(|name| file(&root.join(name), &format!("waterbodies/{name}"), 4096).unwrap())
        .collect();
    let result = json!({"enabled":true,"files":expected,"count":1,"plan_estimated_bytes":4,"phase_seconds":{"total":0.5}});
    let state = json!({"schema_version":1,"signature":"fixture","result_sha256":hash(&result),"result":result});
    fs::write(root.join(STATE), state.to_string()).unwrap();
    let cached = reused(dir.path(), "fixture", limits).unwrap();
    let value = serde_json::to_value(&cached).unwrap();
    assert_eq!(value["files"], result["files"]);
    assert_eq!(value["plan_estimated_bytes"], 0);
    assert!(reused(dir.path(), "changed", limits).is_none());
    fs::write(root.join("W1/a"), "W1/b").unwrap();
    assert!(reused(dir.path(), "fixture", limits).is_none());
    fs::write(root.join("W1/a"), "W1/a").unwrap();
    fs::remove_file(root.join("index.json")).unwrap();
    assert!(reused(dir.path(), "fixture", limits).is_none());
}

#[cfg(unix)]
#[test]
fn waterbody_snapshot_rejects_symlinks_at_both_levels() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    let limits = Limits {
        file: 4096,
        publication: 8192,
    };
    fs::create_dir(root.join("W1")).unwrap();
    fs::write(root.join("W1/data"), "data").unwrap();
    for (name, target) in [("W2", "W1"), ("W1/link", "data")] {
        let path = root.join(name);
        std::os::unix::fs::symlink(target, &path).unwrap();
        assert!(snapshot_files(root, limits)
            .unwrap_err()
            .contains("invalid standing-water snapshot"));
        fs::remove_file(path).unwrap();
    }
}

#[test]
fn verification_requires_matching_files_and_index_before_install() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    let limits = Limits {
        file: 128,
        publication: 1024,
    };
    let index = root.join("index.json");
    fs::write(&index, "index").unwrap();
    let mut digest = crate::waterbody_publication::FileDigest::default();
    let verify = |hash| capture_verified(json!({"enabled":true}), root, limits, hash);
    assert!(verify(crate::waterbody_publication::FileDigest::default().finish()).is_ok());
    for id in ["Q1", "Q10", "W-1"] {
        fs::create_dir(root.join(id)).unwrap();
        let name = format!("{id}/waterbody.json.gz");
        let path = root.join(&name);
        fs::write(&path, id).unwrap();
        digest
            .push(&file(&path, &format!("waterbodies/{name}"), 128).unwrap())
            .unwrap();
    }
    let expected = digest.finish();
    let result = verify(expected).unwrap().into_value().unwrap();
    assert_eq!(
        result["files"],
        json!(snapshot_files(root, limits).unwrap())
    );
    fs::remove_file(&index).unwrap();
    assert!(verify(expected).is_err());
    fs::write(&index, "index").unwrap();
    let detail = root.join("Q1/waterbody.json.gz");
    fs::write(&detail, "Q2").unwrap();
    assert!(verify(expected).is_err());
    fs::write(&detail, "Q1").unwrap();
    fs::write(root.join("Q1/extra"), "unexpected").unwrap();
    assert!(verify(expected).is_err());
    fs::remove_file(root.join("Q1/extra")).unwrap();
    fs::remove_file(detail).unwrap();
    assert!(verify(expected).is_err());
}
