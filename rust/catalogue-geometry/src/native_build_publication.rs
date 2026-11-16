//! Coherent global data snapshot using established manifest and tile contracts.
use super::*;
use crate::area_json::Node;
use crate::artifact_json::{encode, named_raw};
use serde_json::value::RawValue;

const STATE: &str = ".native-publication-state.json";
const BACKUP: &str = ".native-site-backup";

fn hash(value: &Value) -> String {
    format!("{:x}", Sha256::digest(serde_json::to_vec(value).unwrap()))
}
fn object(v: &Value, keys: &[&str]) -> String {
    named_raw(
        keys.iter()
            .filter(|k| v.get(**k).is_some())
            .map(|k| (*k, encode(&v[*k]))),
    )
}
fn geometry(v: &Value) -> String {
    if v.is_null() {
        "null".into()
    } else {
        object(v, &["type", "coordinates"])
    }
}
fn water_properties(v: &Value) -> Vec<(&'static str, String)> {
    [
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
    ]
    .into_iter()
    .map(|k| (k, encode(&v[k])))
    .collect()
}
fn feature(v: &Value) -> String {
    if v["properties"]["entity_kind"] == "waterbody" {
        named_raw([
            ("type", encode(&v["type"])),
            ("id", encode(&v["id"])),
            ("bbox", encode(&v["bbox"])),
            ("geometry", geometry(&v["geometry"])),
            ("properties", named_raw(water_properties(&v["properties"]))),
        ])
    } else {
        let mut fields = vec![
            ("type", encode(&v["type"])),
            ("id", encode(&v["id"])),
            (
                "properties",
                object(
                    &v["properties"],
                    &[
                        "feature_type",
                        "wikidata_id",
                        "name",
                        "waterway_types",
                        "osm_relation_ids",
                        "osm_way_ids",
                        "geometry_complete",
                        "river_id",
                        "diagram_available",
                    ],
                ),
            ),
            ("geometry", geometry(&v["geometry"])),
        ];
        if v.get("bbox").is_some() {
            fields.push(("bbox", encode(&v["bbox"])));
        }
        named_raw(fields)
    }
}
fn catalogue_json(catalogue: &Value) -> Result<String, String> {
    let features = catalogue["features"]
        .as_array()
        .ok_or("invalid publication catalogue")?;
    let mut fields = vec![
        ("type", "\"FeatureCollection\"".into()),
        ("schema_version", "1".into()),
        (
            "generator",
            object(&catalogue["generator"], &["name", "version"]),
        ),
        (
            "features",
            format!(
                "[{}]",
                features.iter().map(feature).collect::<Vec<_>>().join(",")
            ),
        ),
    ];
    if let Some(bbox) = catalogue.get("region_bbox") {
        fields.insert(3, ("region_bbox", encode(bbox)));
    }
    if catalogue.get("bbox").is_some() {
        fields.push(("bbox", encode(&catalogue["bbox"])));
    }
    Ok(named_raw(fields) + "\n")
}
fn water_entry(v: &Value) -> String {
    let mut fields = water_properties(v);
    fields.extend([
        ("bbox", encode(&v["bbox"])),
        ("lawa_ids", encode(&v["lawa_ids"])),
        ("connected_river_ids", encode(&v["connected_river_ids"])),
        (
            "artifacts",
            object(&v["artifacts"], &["river_json", "geojson", "svg"]),
        ),
    ]);
    for key in ["mouth_receiver_name", "search_names"] {
        if let Some(value) = v.get(key) {
            fields.push((key, encode(value)));
        }
    }
    named_raw(fields)
}
fn read(path: &Path, limit: u64) -> Result<String, String> {
    let mut text = String::new();
    fs::File::open(path)
        .map_err(|e| e.to_string())?
        .take(limit + 1)
        .read_to_string(&mut text)
        .map_err(|e| e.to_string())?;
    if text.len() as u64 > limit {
        return Err("publication input byte limit exceeded".into());
    }
    Ok(text)
}
fn link(source: &Path, target: &Path, limit: u64) -> Result<(), String> {
    if !fs::symlink_metadata(source)
        .map_err(|e| e.to_string())?
        .file_type()
        .is_file()
    {
        return Err("publication requires ordinary source files".into());
    }
    file(source, "input", limit)?;
    fs::create_dir_all(target.parent().ok_or("invalid publication path")?)
        .map_err(|e| e.to_string())?;
    if fs::hard_link(source, target).is_err() {
        fs::copy(source, target).map_err(|e| e.to_string())?;
    }
    Ok(())
}
fn files(
    root: &Path,
    directory: &Path,
    depth: usize,
    limit: u64,
    out: &mut Vec<Value>,
) -> Result<(), String> {
    if depth > 4 {
        return Err("publication directory depth exceeded".into());
    }
    let mut entries = fs::read_dir(directory)
        .map_err(|e| e.to_string())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    entries.sort_by_key(|e| e.file_name());
    for entry in entries {
        if directory == root && entry.file_name() == STATE {
            continue;
        }
        if directory == root && cache::external_catchment(&entry.file_name()) {
            continue;
        }
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        if kind.is_dir() {
            files(root, &entry.path(), depth + 1, limit, out)?;
        } else if kind.is_file() {
            let path = entry.path();
            let relative = path.strip_prefix(root).map_err(|e| e.to_string())?;
            out.push(file(
                &path,
                &format!("site/{}", relative.to_string_lossy()),
                limit,
            )?);
        } else {
            return Err("symlink or special file in publication snapshot".into());
        }
    }
    Ok(())
}
fn snapshot_files(root: &Path, limit: u64) -> Result<Vec<Value>, String> {
    let mut out = Vec::new();
    files(root, root, 0, limit, &mut out)?;
    Ok(out)
}
fn reused(root: &Path, signature: &str, limit: u64) -> Option<Value> {
    let root = root.join("site");
    cache::directory(&root).ok()?;
    let state = root.join(STATE);
    if !fs::symlink_metadata(&state).ok()?.file_type().is_file() {
        return None;
    }
    let text = read(&state, limit).ok()?;
    let state: Value = serde_json::from_str(&text).ok()?;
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
    result["estimated_plan_bytes"] = json!(0);
    Some(result)
}

struct Preparation {
    selected: BTreeMap<String, Value>,
    web: Option<website::Prepared>,
    signature: String,
}

fn prepare(r: &Request, rows: &[Value], base: &str, water: &Value) -> Result<Preparation, String> {
    let selected = cache::successful_files(rows);
    let web = r
        .website
        .as_ref()
        .map(|w| website::prepare(w, r.file_limit_bytes))
        .transpose()?;
    let signature = hash(&json!({"schema_version":2,"base":base,"rivers":selected,
        "region_bbox":r.publication_bbox.or(r.selection.as_ref().and_then(|s|s.region_bbox)),
        "website":web.as_ref().map(|w|&w.signature),"waterbodies_enabled":r.waterbodies,"waterbody_files":water.get("files")}));
    Ok(Preparation {
        selected,
        web,
        signature,
    })
}

pub(super) fn cached(
    r: &Request,
    rows: &[Value],
    base: &str,
    water: &Value,
) -> Result<Option<Value>, String> {
    if !r.incremental {
        return Ok(None);
    }
    let prepared = prepare(r, rows, base, water)?;
    Ok(reused(
        &r.output_path,
        &prepared.signature,
        r.file_limit_bytes,
    ))
}

pub(super) fn publish(
    store: &Store,
    r: &Request,
    rows: &[Value],
    base: &str,
    water: &Value,
    staging: &Path,
) -> Result<Value, String> {
    let Preparation {
        selected,
        web,
        signature,
    } = prepare(r, rows, base, water)?;
    if r.incremental {
        if let Some(result) = reused(&r.output_path, &signature, r.file_limit_bytes) {
            return Ok(result);
        }
    }
    let started = Instant::now();
    let target = staging.join("site");
    fs::create_dir(&target).map_err(|e| e.to_string())?;
    let phase = memory::Phase::start("manifest");
    let mut case_dirs = Vec::new();
    for id in selected.keys() {
        let directory = target.join("rivers").join(id);
        for (source, name) in [
            ("river.json", "river.json".to_owned()),
            ("river.svg", format!("{id}.svg")),
            ("river.geojson", format!("{id}.geojson")),
        ] {
            link(
                &r.output_path.join("rivers").join(id).join(source),
                &directory.join(name),
                r.file_limit_bytes,
            )?;
        }
        case_dirs.push(directory);
    }
    crate::manifest::publish(
        json!({"schema_version":51,"mode":"write","case_dirs":case_dirs,
        "base_dir":target,"generator_version":env!("CARGO_PKG_VERSION"),"output_path":target.join("manifest.json")}),
    )?;
    let text = read(&target.join("manifest.json"), r.file_limit_bytes)?;
    let raw: &RawValue = serde_json::from_str(&text).map_err(|e| e.to_string())?;
    let mut manifest = Node::parse(raw)?;
    drop(text);
    phase.complete();
    let phase = memory::Phase::start("catalogue");
    let mut catalogue = crate::raw::retained_catalogue(
        &store.datasets["region"].0,
        json!({"name":"osm-river-fahrplan","version":env!("CARGO_PKG_VERSION")}),
    )?["catalogue"]
        .take();
    if let Some(bbox) = r
        .publication_bbox
        .or(r.selection.as_ref().and_then(|s| s.region_bbox))
    {
        selection::filter_catalogue(&mut catalogue, bbox)?;
    }
    for f in catalogue["features"]
        .as_array_mut()
        .ok_or("invalid publication features")?
    {
        let props = &mut f["properties"];
        let id = props["river_id"]
            .as_str()
            .or_else(|| props["wikidata_id"].as_str())
            .ok_or("missing publication identity")?;
        let available = selected.contains_key(id);
        props["diagram_available"] = json!(available);
    }
    let water_count = if r.waterbodies {
        for ack in water["files"].as_array().ok_or("missing waterbody files")? {
            let path = ack["path"].as_str().ok_or("invalid waterbody path")?;
            if path != "waterbodies/index.json" {
                link(
                    &r.output_path.join(path),
                    &target.join(path),
                    r.file_limit_bytes,
                )?;
            }
        }
        let index: Value = serde_json::from_str(&read(
            &r.output_path.join("waterbodies/index.json"),
            r.file_limit_bytes,
        )?)
        .map_err(|e| e.to_string())?;
        let Node::Array(entries) = manifest
            .get_mut("rivers")
            .ok_or("missing publication rivers")?
        else {
            return Err("invalid publication rivers".into());
        };
        for e in index["entries"]
            .as_array()
            .ok_or("invalid waterbody entries")?
        {
            let text = water_entry(e);
            let raw: &RawValue = serde_json::from_str(&text).map_err(|e| e.to_string())?;
            entries.push(Node::parse(raw)?);
        }
        let features = index["features"]
            .as_array()
            .ok_or("invalid waterbody features")?;
        catalogue["features"]
            .as_array_mut()
            .unwrap()
            .extend(features.iter().cloned());
        features.len()
    } else {
        0
    };
    let features = catalogue["features"].as_array().unwrap();
    let mut bbox: Option<[f64; 4]> = None;
    for f in features {
        if let Some(b) = f.get("bbox") {
            let b: [f64; 4] = serde_json::from_value(b.clone()).map_err(|e| e.to_string())?;
            match &mut bbox {
                None => bbox = Some(b),
                Some(a) => {
                    for i in 0..2 {
                        if b[i] < a[i] {
                            a[i] = b[i];
                        }
                        if b[i + 2] > a[i + 2] {
                            a[i + 2] = b[i + 2];
                        }
                    }
                }
            }
        }
    }
    if let Some(b) = bbox {
        catalogue["bbox"] = json!(b);
    }
    let mut bytes = SerializedBytes::default();
    serde_json::to_writer(&mut bytes, &catalogue).map_err(|e| e.to_string())?;
    let manifest_text = manifest.encode() + "\n";
    drop(manifest);
    let manifest = manifest_text;
    let estimate = bytes
        .0
        .checked_add(manifest.len())
        .and_then(|n| n.checked_mul(16))
        .and_then(|n| n.checked_add(web.as_ref().map_or(0, |w| w.estimated_bytes)))
        .ok_or("publication plan estimate overflow")?;
    let held = store
        .bytes
        .saturating_add(store.dataset_bytes)
        .saturating_add(store.regional_bytes)
        .saturating_add(store.area_bytes);
    if estimate > r.retained_limit_bytes.saturating_sub(held) {
        return Err("retained publication plan byte estimate limit exceeded".into());
    }
    crate::artifact_json::write(&target.join("manifest.json"), &manifest)?;
    crate::artifact_json::write(
        &target.join("catalogue.geojson"),
        &catalogue_json(&catalogue)?,
    )?;
    phase.complete();
    let phase = memory::Phase::start("catalogue_tiles");
    let catalogue_count = catalogue["features"].as_array().unwrap().len();
    let runtime = &r.model_configuration["features"];
    let mut tile_request = json!({"schema_version":53,"catalogue":null,
        "manifest":serde_json::from_str::<Value>(&manifest).map_err(|e|e.to_string())?,
        "geos_library":runtime["geos_library"],"geos_version":runtime["geos_version"],"output_dir":target});
    tile_request["catalogue"] = catalogue;
    let tiles = crate::catalogue_tiles::publish(tile_request)?;
    phase.complete();
    let phase = memory::Phase::start("website");
    let website = match (&r.website, web) {
        (Some(request), Some(prepared)) => website::publish(
            request,
            prepared,
            &target,
            &serde_json::from_str::<Value>(&manifest).map_err(|e| e.to_string())?,
            &r.casefold,
            r.file_limit_bytes,
            &r.paths,
            &r.osmium_command,
        )?,
        _ => json!({"enabled":false}),
    };
    phase.complete();
    drop(manifest);
    let phase = memory::Phase::start("site_install");
    let result = json!({"enabled":true,"website":website,"cache_status":"published","rivers":selected.len(),"waterbodies":water_count,
        "catalogue_features":catalogue_count,"tiles":tiles["files"].as_array().ok_or("invalid publication tiles")?.len(),
        "estimated_plan_bytes":estimate,"files":snapshot_files(&target,r.file_limit_bytes)?,"phase_seconds":{"total":started.elapsed().as_secs_f64()}});
    let state = json!({"schema_version":1,"signature":signature,"result_sha256":hash(&result),"result":result});
    crate::artifact_json::write(&target.join(STATE), &state.to_string())?;
    waterbodies::install_named(&r.output_path, &target, "site", BACKUP)?;
    phase.complete();
    Ok(result)
}

#[cfg(test)]
mod cache_tests {
    use super::*;

    fn snapshot(root: &Path) -> Value {
        let site = root.join("site");
        fs::create_dir(&site).unwrap();
        fs::write(site.join("index.html"), "native page").unwrap();
        fs::write(site.join("catchments.js"), "native script").unwrap();
        let result = json!({"enabled":true,"cache_status":"published",
            "files":snapshot_files(&site, 4096).unwrap(),
            "phase_seconds":{"total":12.0},"estimated_plan_bytes":123});
        let state = json!({"schema_version":1,"signature":"fixture",
            "result_sha256":hash(&result),"result":result});
        fs::write(site.join(STATE), state.to_string()).unwrap();
        result
    }

    #[test]
    fn official_catchment_additions_do_not_invalidate_native_publication() {
        let root = tempfile::tempdir().unwrap();
        let original = snapshot(root.path());
        let site = root.path().join("site");
        assert!(reused(root.path(), "fixture", 4096).is_some());
        fs::create_dir(site.join("catchments")).unwrap();
        fs::write(site.join("catchments/Q1-0123456789abcdef.geojson"), "area").unwrap();
        for name in [
            "catchments-index.json",
            "catchments-state.json",
            "catchments-report.json",
            "catchments-audit.csv",
            "catchments-official.csv",
        ] {
            fs::write(site.join(name), "official result").unwrap();
        }
        let result = reused(root.path(), "fixture", 4096)
            .expect("GKZ helper must preserve the native cache");
        assert_eq!(result["files"], original["files"]);
        assert_eq!(result["cache_status"], "reused");
        assert_eq!(result["phase_seconds"], json!({}));
        assert_eq!(result["estimated_plan_bytes"], 0);
        fs::write(site.join("catchments-report.json"), "updated report").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_some());
    }

    #[test]
    fn native_catchments_script_and_other_native_files_remain_content_bound() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let site = root.path().join("site");
        // Equal byte count must not hide a changed native asset.
        fs::write(site.join("catchments.js"), "edited script").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
        fs::write(site.join("catchments.js"), "native script").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_some());
        fs::write(site.join("unexpected.json"), "new").unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
        fs::remove_file(site.join("unexpected.json")).unwrap();
        fs::remove_file(site.join("index.html")).unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }

    #[test]
    fn reserved_catchment_names_are_excluded_only_at_the_site_root() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let nested = root.path().join("site/rivers");
        fs::create_dir(&nested).unwrap();
        fs::write(
            nested.join("catchments-report.json"),
            "unexpected nested file",
        )
        .unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }

    #[cfg(unix)]
    #[test]
    fn native_assets_cannot_be_replaced_with_symlinks() {
        let root = tempfile::tempdir().unwrap();
        snapshot(root.path());
        let asset = root.path().join("site/catchments.js");
        let external = root.path().join("external.js");
        fs::write(&external, "native script").unwrap();
        fs::remove_file(&asset).unwrap();
        std::os::unix::fs::symlink(external, asset).unwrap();
        assert!(reused(root.path(), "fixture", 4096).is_none());
    }
}
