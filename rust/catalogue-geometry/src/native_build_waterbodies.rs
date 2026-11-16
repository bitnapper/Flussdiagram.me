//! One content-bound standing-water snapshot, derived from successful river files.
use super::*;
use crate::artifact_json::{encode, named_raw};

const BACKUP: &str = ".native-waterbodies-backup";
const STATE: &str = ".native-waterbodies-state.json";

fn hash(value: &Value) -> String {
    format!("{:x}", Sha256::digest(serde_json::to_vec(value).unwrap()))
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
fn prepared_json(data: &crate::pbf::Imported, plan: &Value) -> Result<String, String> {
    let orders = data
        .tag_orders
        .as_ref()
        .ok_or("missing waterbody tag order")?;
    let mut records = Vec::new();
    for record in plan["records"]
        .as_array()
        .ok_or("invalid waterbody records")?
    {
        let model = &record["model"];
        let mut objects = Vec::new();
        for o in model["metadata"]["osm_objects"]
            .as_array()
            .ok_or("invalid waterbody objects")?
        {
            let id = o["osm_id"].as_i64().ok_or("invalid waterbody OSM ID")?;
            let (tags, keys) = match o["object_type"].as_str() {
                Some("way") => (&data.ways[&id].tags, orders.ways.get(&id)),
                Some("relation") => (&data.relations[&id].tags, orders.relations.get(&id)),
                _ => return Err("invalid waterbody object type".into()),
            };
            let keys: Vec<_> = keys
                .map(|v| v.iter().collect())
                .unwrap_or_else(|| tags.keys().collect());
            let tags = named_raw(
                keys.into_iter()
                    .map(|k| (k.as_str(), encode(&json!(tags[k])))),
            );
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
        records.push(named_raw([
            ("model", model),
            ("feature", feature),
            ("geojson", geojson),
        ]));
    }
    Ok(named_raw([
        ("records", array(records)),
        ("findings", encode(&plan["findings"])),
        ("fallback", encode(&plan["fallback"])),
    ]))
}

fn snapshot_files(root: &Path, limit: u64) -> Result<Vec<Value>, String> {
    let mut paths = Vec::new();
    for entry in fs::read_dir(root).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let name = entry.file_name();
        if name == STATE {
            continue;
        }
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        if kind.is_symlink() {
            return Err("symlink in standing-water snapshot".into());
        }
        if kind.is_dir() {
            for child in fs::read_dir(entry.path()).map_err(|e| e.to_string())? {
                let child = child.map_err(|e| e.to_string())?;
                if !child.file_type().map_err(|e| e.to_string())?.is_file() {
                    return Err("invalid standing-water snapshot member".into());
                }
                paths.push(child.path());
            }
        } else if kind.is_file() {
            paths.push(entry.path());
        } else {
            return Err("invalid standing-water snapshot entry".into());
        }
    }
    paths.sort();
    paths
        .into_iter()
        .map(|p| {
            file(
                &p,
                &format!(
                    "waterbodies/{}",
                    p.strip_prefix(root)
                        .map_err(|e| e.to_string())?
                        .to_string_lossy()
                ),
                limit,
            )
        })
        .collect()
}
fn reused(root: &Path, signature: &str, limit: u64) -> Option<Value> {
    let root = root.join("waterbodies");
    cache::directory(&root).ok()?;
    let state = root.join(STATE);
    if !fs::symlink_metadata(&state).ok()?.file_type().is_file() {
        return None;
    }
    let mut bytes = Vec::new();
    fs::File::open(state)
        .ok()?
        .take(limit.saturating_add(65537))
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() as u64 > limit.saturating_add(65536) {
        return None;
    }
    let state: Value = serde_json::from_slice(&bytes).ok()?;
    let mut result = state["result"].clone();
    if state["schema_version"] != 1
        || state["signature"] != signature
        || state["result_sha256"] != hash(&result)
        || result["files"] != json!(snapshot_files(&root, limit).ok()?)
    {
        return None;
    }
    result["cache_status"] = json!("reused");
    result["phase_seconds"] = json!({});
    result["plan_estimated_bytes"] = json!(0);
    Some(result)
}

pub(super) fn cached(r: &Request, rows: &[Value], base: &str) -> Option<Value> {
    if !r.incremental {
        return None;
    }
    let successful = cache::successful_files(rows);
    let signature = hash(&json!({"schema_version":2,"base":base,"rivers":successful}));
    reused(&r.output_path, &signature, r.file_limit_bytes)
}

pub(super) fn publish(
    store: &Store,
    r: &Request,
    rows: &[Value],
    base_signature: &str,
    staging: &Path,
) -> Result<Value, String> {
    let successful = cache::successful_files(rows);
    let signature = hash(&json!({"schema_version":2,"base":base_signature,"rivers":successful}));
    if r.incremental {
        if let Some(result) = reused(&r.output_path, &signature, r.file_limit_bytes) {
            return Ok(result);
        }
    }
    let started = Instant::now();
    let data = &store.datasets["region"].0;
    let ids: Vec<_> = successful.keys().cloned().collect();
    let features = &r.model_configuration["features"];
    let phase = memory::Phase::start("waterbody_plan");
    let mut prepared = if ids.is_empty() {
        json!({"records":[],"findings":[],"fallback":{}})
    } else {
        let catalogue_phase = memory::Phase::start("waterbody_catalogue");
        let mut catalogue = crate::raw::retained_catalogue(
            data,
            json!({"name":"osm-river-fahrplan","version":env!("CARGO_PKG_VERSION")}),
        )?["catalogue"]
            .take();
        catalogue["features"]
            .as_array_mut()
            .ok_or("invalid source catalogue")?
            .retain(|f| {
                let props = &f["properties"];
                props["river_id"]
                    .as_str()
                    .or_else(|| props["wikidata_id"].as_str())
                    .is_some_and(|id| successful.contains_key(id))
            });
        catalogue_phase.complete();
        let mut request = json!({"schema_version":109,"mode":"prepare","diagnostics":true,
            "geos_library":features["geos_library"],"geos_version":features["geos_version"],
            "geodesic_runtime":r.model_configuration["start"]["geodesic_runtime"],
            "sum_mode":r.model_configuration["start"]["sum_mode"],"catalogue":null,"successful_ids":ids});
        request["catalogue"] = catalogue;
        crate::connected_waterbodies::prepare_retained(data, request)?
    };
    phase.complete();
    let mut bytes = SerializedBytes::default();
    serde_json::to_writer(&mut bytes, &prepared).map_err(|e| e.to_string())?;
    let estimate = bytes
        .0
        .checked_mul(16)
        .ok_or("standing-water plan estimate overflow")?;
    let held = store
        .bytes
        .saturating_add(store.dataset_bytes)
        .saturating_add(store.regional_bytes)
        .saturating_add(store.area_bytes);
    if estimate > r.retained_limit_bytes.saturating_sub(held) {
        return Err("retained standing-water plan byte estimate limit exceeded".into());
    }
    let publication = staging.join("standing-water-publication");
    fs::create_dir(&publication).map_err(|e| e.to_string())?;
    let entries: Vec<_> = ids.iter().map(|id| json!({"river_id":id,"artifacts":{
        "river_json":format!("rivers/{id}/river.json"),"geojson":format!("rivers/{id}/river.geojson")}})).collect();
    let phase = memory::Phase::start("waterbody_artifacts");
    let encode_phase = memory::Phase::start("waterbody_encode");
    let encoded = prepared_json(data, &prepared)?;
    // Installation only needs waterbody features and findings, not all river
    // fallback geometries and the complete duplicate model/GeoJSON plan.
    let water_features = prepared["records"]
        .as_array_mut()
        .ok_or("invalid waterbody records")?
        .iter_mut()
        .map(|v| v["feature"].take())
        .collect::<Vec<_>>();
    let findings = prepared["findings"].take();
    drop(prepared);
    encode_phase.complete();
    let publish_phase = memory::Phase::start("waterbody_publish");
    let mut request = json!({"schema_version":111,"diagnostics":true,"prepared_json":null,
        "catalogue_json":"{\"features\":[]}","manifest_json":json!({"rivers":entries}).to_string(),
        "source_root":r.output_path,"staging_root":publication,"input_limit_bytes":r.file_limit_bytes,
        "output_limit_bytes":r.file_limit_bytes,"standalone_svg":false,
        "geos_library":features["geos_library"],"geos_version":features["geos_version"]});
    request["prepared_json"] = Value::String(encoded);
    let ack = crate::waterbody_publication::publish(request)?;
    publish_phase.complete();
    phase.complete();
    let phase = memory::Phase::start("waterbody_install");
    let published = publication.join("result");
    for ack in ack["files"]
        .as_array()
        .ok_or("missing waterbody file acknowledgements")?
    {
        let path = ack["path"].as_str().ok_or("missing waterbody path")?;
        if file(&published.join(path), path, r.file_limit_bytes)? != *ack {
            return Err("standing-water publication hash mismatch".into());
        }
    }
    let snapshot = published.join("waterbodies");
    if !snapshot.exists() {
        fs::create_dir(&snapshot).map_err(|e| e.to_string())?;
    }
    let manifest: Value = serde_json::from_slice(
        &fs::read(published.join("manifest.json")).map_err(|e| e.to_string())?,
    )
    .map_err(|e| e.to_string())?;
    let entries: Vec<_> = manifest["rivers"]
        .as_array()
        .ok_or("invalid waterbody manifest")?
        .iter()
        .filter(|e| e["entity_kind"] == "waterbody")
        .cloned()
        .collect();
    let index = json!({"schema_version":1,"successful_river_ids":ids,"entries":entries,"features":water_features,"geometry_findings":findings});
    crate::artifact_json::write(&snapshot.join("index.json"), &index.to_string())?;
    let result = json!({"enabled":true,"cache_status":"published","count":ack["count"],
        "geometry_findings":findings,"files":snapshot_files(&snapshot,r.file_limit_bytes)?,
        "plan_estimated_bytes":estimate,"phase_seconds":{"total":started.elapsed().as_secs_f64()}});
    let state = json!({"schema_version":1,"signature":signature,"result_sha256":hash(&result),"result":result});
    crate::artifact_json::write(&snapshot.join(STATE), &state.to_string())?;
    install(&r.output_path, &snapshot)?;
    phase.complete();
    Ok(result)
}
