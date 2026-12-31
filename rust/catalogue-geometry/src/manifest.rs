//! Read and validate rendered artifacts before constructing a browser manifest.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: String,
    case_dirs: Vec<PathBuf>,
    base_dir: PathBuf,
    generator_version: String,
    #[serde(default)]
    output_path: Option<PathBuf>,
}
fn entry_json(entry: &Value) -> String {
    let mut fields = Vec::new();
    for key in [
        "wikidata_id",
        "name",
        "length_km",
        "source_kind",
        "bbox",
        "osm_way_ids",
        "osm_relation_ids",
        "lawa_ids",
        "geojson_schema_version",
    ] {
        fields.push((key, crate::artifact_json::encode(&entry[key])));
    }
    let artifacts = &entry["artifacts"];
    let mut keys = if artifacts["browser_diagram"] == true {
        vec!["river_json", "browser_diagram"]
    } else {
        vec!["svg", "river_json", "geojson"]
    };
    if artifacts.get("standalone_svg").is_some() {
        keys.push("standalone_svg")
    }
    fields.push((
        "artifacts",
        crate::artifact_json::object(keys.into_iter().map(|key| (key, &artifacts[key]))),
    ));
    if let Some(id) = entry.get("river_id") {
        fields.push(("river_id", crate::artifact_json::encode(id)));
    }
    if let Some(name) = entry.get("mouth_receiver_name") {
        fields.push(("mouth_receiver_name", crate::artifact_json::encode(name)));
    }
    if let Some(id) = entry.get("mouth_way_id") {
        fields.push(("mouth_way_id", crate::artifact_json::encode(id)));
    }
    if let Some(names) = entry.get("search_names") {
        fields.push(("search_names", crate::artifact_json::encode(names)));
    }
    crate::artifact_json::named_raw(fields)
}

/// Native publication visits the unique IDs of a BTreeMap in lexical order.
pub(crate) fn staged_entry(id: &str, case: &Path, base: &Path) -> Result<String, String> {
    let value = entry(case, base)?;
    if identity(&value).as_str() != Some(id) {
        return Err("manifest identity differs from directory".into());
    }
    Ok(entry_json(&value))
}

pub(crate) fn artifact_json(manifest: &Value) -> String {
    let entries = manifest["rivers"]
        .as_array()
        .unwrap()
        .iter()
        .map(entry_json)
        .collect::<Vec<_>>()
        .join(",");
    let generator = &manifest["generator"];
    format!(
        "{}\n",
        crate::artifact_json::named_raw([
            (
                "schema_version",
                crate::artifact_json::encode(&manifest["schema_version"])
            ),
            (
                "generator",
                crate::artifact_json::object([
                    ("name", &generator["name"]),
                    ("version", &generator["version"])
                ])
            ),
            ("rivers", format!("[{entries}]")),
        ])
    )
}
fn truth(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(v: &'a Value, key: &str) -> &'a Value {
    v.get(key).unwrap_or(&Value::Null)
}
fn identity(v: &Value) -> &Value {
    let river = get(v, "river_id");
    if truth(river) {
        river
    } else {
        get(v, "wikidata_id")
    }
}
fn repr(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(s) => format!("'{s}'"),
        _ => v.to_string(),
    }
}
fn read(path: &Path) -> Result<Value, String> {
    serde_json::from_slice(&std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?)
        .map_err(|e| format!("{}: {e}", path.display()))
}
fn validate<'a>(geo: &'a Value, path: &Path) -> Result<(&'a Value, &'a Value), String> {
    let path = path.display();
    if !geo.is_object() {
        return Err(format!("Ungültige GeoJSON-Collection: {path}"));
    }
    if get(geo, "schema_version").as_f64() != Some(2.) {
        return Err(format!(
            "Nicht unterstützte River-GeoJSON-Schemaversion: {}; erwartet 2: {path}",
            repr(get(geo, "schema_version"))
        ));
    }
    let features = get(geo, "features")
        .as_array()
        .filter(|f| !f.is_empty())
        .ok_or_else(|| format!("Ungültige GeoJSON-Collection: {path}"))?;
    if get(geo, "type") != "FeatureCollection" {
        return Err(format!("Ungültige GeoJSON-Collection: {path}"));
    }
    for (index, feature) in features.iter().enumerate() {
        if !feature.is_object() || get(feature, "type") != "Feature" {
            return Err(format!(
                "Ungültiges GeoJSON-Feature an Position {index}: {path}"
            ));
        }
        let id = get(feature, "id")
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or_else(|| {
                format!("GeoJSON-Feature ohne gültige ID an Position {index}: {path}")
            })?;
        let properties = get(feature, "properties");
        if !properties.is_object() {
            return Err(format!("GeoJSON-Feature {id} ohne Properties: {path}"));
        }
        let expected = if index == 0 {
            "main_stem"
        } else {
            "diagram_object"
        };
        if get(properties, "feature_type") != expected {
            return Err(format!(
                "GeoJSON-Feature {id} benötigt feature_type={expected}: {path}"
            ));
        }
        if index != 0 {
            if get(properties, "diagram_object_type")
                .as_str()
                .is_none_or(str::is_empty)
            {
                return Err(format!(
                    "GeoJSON-Diagrammobjekt {id} ohne gültigen diagram_object_type: {path}"
                ));
            }
            let mut identity_count = 0;
            for key in ["osm_node_ids", "osm_way_ids", "osm_relation_ids"] {
                let values = get(properties, key).as_array().ok_or_else(|| {
                    format!("GeoJSON-Diagrammobjekt {id} benötigt {key} als Liste: {path}")
                })?;
                if values.iter().any(|v| v.as_i64().is_none_or(|id| id <= 0)) {
                    return Err(format!(
                        "GeoJSON-Diagrammobjekt {id} enthält ungültige OSM-IDs in {key}: {path}"
                    ));
                }
                let unique: HashSet<_> = values.iter().map(|v| v.as_i64().unwrap()).collect();
                if unique.len() != values.len() {
                    return Err(format!(
                        "GeoJSON-Diagrammobjekt {id} enthält doppelte OSM-IDs in {key}: {path}"
                    ));
                }
                identity_count += values.len();
            }
            if identity_count == 0 {
                return Err(format!(
                    "GeoJSON-Diagrammobjekt {id} enthält keine OSM-Identität: {path}"
                ));
            }
        }
    }
    let bbox = get(geo, "bbox");
    if bbox.as_array().is_none_or(|v| v.len() != 4) {
        return Err(format!("GeoJSON ohne gültige bbox: {path}"));
    }
    Ok((&features[0]["properties"], bbox))
}
fn relative(path: &Path, base: &Path) -> Result<String, String> {
    let path = std::fs::canonicalize(path).map_err(|e| e.to_string())?;
    let base = std::fs::canonicalize(base).map_err(|e| e.to_string())?;
    path.strip_prefix(base)
        .map(|p| {
            if std::path::MAIN_SEPARATOR == '\\' {
                p.to_string_lossy().replace('\\', "/")
            } else {
                p.to_string_lossy().into_owned()
            }
        })
        .map_err(|_| {
            format!(
                "Artefakt liegt außerhalb des Manifestverzeichnisses: {}",
                path.display()
            )
        })
}
fn is_main_osm_object(record: &Value) -> bool {
    match get(record, "roles") {
        Value::Array(roles) => roles.iter().any(|role| role == "main"),
        Value::String(roles) => roles.contains("main"),
        Value::Object(roles) => roles.contains_key("main"),
        _ => false,
    }
}

pub(crate) fn osm_search_names(model: &Value) -> BTreeSet<&str> {
    const KEYS: [&str; 13] = [
        "name",
        "name:de",
        "name:en",
        "nickname",
        "full_name",
        "short_name",
        "alt_name",
        "old_name",
        "official_name",
        "loc_name",
        "reg_name",
        "nat_name",
        "int_name",
    ];
    let mut names = BTreeSet::new();
    let primary_name = model["name"].as_str();
    if let Some(records) = model["metadata"]["osm_objects"].as_array() {
        for record in records.iter().filter(|record| is_main_osm_object(record)) {
            if !matches!(record["object_type"].as_str(), Some("way" | "relation")) {
                continue;
            }
            for key in KEYS {
                if let Some(value) = record["tags"][key].as_str() {
                    names.extend(
                        value
                            .split(';')
                            .map(|part| {
                                part.trim_matches(|c: char| {
                                    c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}')
                                })
                            })
                            .filter(|name| !name.is_empty() && Some(*name) != primary_name),
                    );
                }
            }
        }
    }
    names
}

fn entry(case: &Path, base: &Path) -> Result<Value, String> {
    detail_entry(case, base, None)
}
pub(crate) fn browser_entry(
    id: &str,
    case: &Path,
    base: &Path,
    limit: u64,
) -> Result<String, String> {
    let value = detail_entry(case, base, Some(limit))?;
    if identity(&value).as_str() != Some(id) {
        return Err("manifest identity differs from directory".into());
    }
    Ok(entry_json(&value))
}
fn detail_entry(case: &Path, base: &Path, limit: Option<u64>) -> Result<Value, String> {
    let browser = limit.is_some();
    let model_path = case.join(if browser {
        "river.json.gz"
    } else {
        "river.json"
    });
    if !model_path.is_file() {
        return Err(format!("River-JSON fehlt: {}", model_path.display()));
    }
    let mut model = if let Some(limit) = limit {
        serde_json::from_slice(&crate::compressed::read(&model_path, limit)?)
            .map_err(|e| e.to_string())?
    } else {
        read(&model_path)?
    };
    let bundled = if browser {
        Some(model["geojson"].take())
    } else {
        None
    };
    let id = identity(&model);
    let name = get(&model, "name");
    if !truth(id) || !truth(name) {
        return Err(format!(
            "River-JSON ohne wikidata_id oder name: {}",
            model_path.display()
        ));
    }
    let id = id.as_str().ok_or("invalid manifest river identity")?;
    let mut paths = vec![
        ("svg", case.join(format!("{id}.svg"))),
        ("river_json", model_path),
        ("geojson", case.join(format!("{id}.geojson"))),
    ];
    if browser {
        paths.retain(|(key, _)| *key == "river_json");
    }
    let missing: Vec<_> = paths
        .iter()
        .filter(|(_, p)| !p.is_file())
        .map(|(key, _)| *key)
        .collect();
    if !missing.is_empty() {
        return Err(format!(
            "Unvollständige Artefakte für {id}: {}",
            missing.join(", ")
        ));
    }
    if !browser {
        let mut svg = Vec::new();
        std::fs::File::open(&paths[0].1)
            .map_err(|e| e.to_string())?
            .take(1024 * 1024)
            .read_to_end(&mut svg)
            .map_err(|e| e.to_string())?;
        let marker = b"data-embedded=\"true\"";
        if !svg.windows(marker.len()).any(|window| window == marker) {
            return Err(format!(
                "Web-SVG ist nicht eingebettet: {}",
                paths[0].1.display()
            ));
        }
        let standalone = case.join(format!("{id}-standalone.svg"));
        if standalone.is_file() {
            paths.push(("standalone_svg", standalone))
        }
    }
    let geo = if let Some(geo) = bundled {
        geo
    } else {
        read(&paths[2].1)?
    };
    let (props, bbox) = validate(&geo, if browser { &paths[0].1 } else { &paths[2].1 })?;
    if identity(props) != identity(&model) {
        return Err(format!(
            "QID stimmt zwischen River-JSON und GeoJSON nicht überein: {id} != {}",
            get(props, "wikidata_id")
                .as_str()
                .map(str::to_owned)
                .unwrap_or_else(|| repr(get(props, "wikidata_id")))
        ));
    }
    let records = get(get(&model, "metadata"), "osm_objects").as_array();
    let mut ways = Vec::new();
    let mut lawa = BTreeSet::new();
    if let Some(records) = records {
        for record in records {
            if !is_main_osm_object(record) {
                continue;
            }
            let kind = get(record, "object_type")
                .as_str()
                .ok_or("invalid manifest OSM type")?;
            if kind == "way" {
                ways.push(
                    get(record, "osm_id")
                        .as_i64()
                        .ok_or("invalid manifest Way ID")?,
                )
            }
            if matches!(kind, "way" | "relation") {
                let tags = get(record, "tags");
                let value = tags
                    .get("ref:fgkz")
                    .unwrap_or(&Value::String(String::new()))
                    .as_str()
                    .ok_or("invalid LAWA reference")?
                    .to_owned();
                for part in value.split(';') {
                    let part = part.trim_matches(|c: char| {
                        c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}')
                    });
                    if !part.is_empty() {
                        lawa.insert(part.to_owned());
                    }
                }
            }
        }
    }
    ways.sort();
    let mut artifacts = serde_json::Map::new();
    if browser {
        artifacts.insert("browser_diagram".into(), json!(true));
    }
    for (key, path) in paths {
        artifacts.insert(key.into(), json!(relative(&path, base)?));
    }
    let mut result = json!({"wikidata_id":get(&model,"wikidata_id"),"name":name,"length_km":get(&model,"main_length_km"),"source_kind":get(&model,"source_kind"),"bbox":bbox,
        "osm_way_ids":ways,"osm_relation_ids":props.get("osm_relation_ids").unwrap_or(&json!([])),"lawa_ids":lawa,"geojson_schema_version":get(&geo,"schema_version"),"artifacts":artifacts});
    if truth(get(&model, "river_id")) {
        result["river_id"] = json!(id)
    }
    if let Some(name) = model["mouth_receiver"]["name"]
        .as_str()
        .filter(|name| !name.is_empty())
    {
        result["mouth_receiver_name"] = json!(name);
    }
    if id.starts_with('W') {
        if let Some(way) = model["metadata"]["mouth_way_id"]
            .as_i64()
            .filter(|way| ways.binary_search(way).is_ok())
        {
            result["mouth_way_id"] = json!(way);
        }
    }
    let names = osm_search_names(&model);
    if !names.is_empty() {
        result["search_names"] = json!(names);
    }
    Ok(result)
}
fn build(r: Request) -> Result<Value, String> {
    if !matches!(
        (r.schema_version, r.mode.as_str(), r.output_path.is_some()),
        (48, "entry" | "build", false) | (51, "write", true)
    ) {
        return Err("invalid manifest schema".into());
    }
    if let Some(path) = &r.output_path {
        if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
            std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
    }
    if r.mode == "entry" {
        if r.case_dirs.len() != 1 {
            return Err("manifest entry requires one directory".into());
        }
        return Ok(json!({"schema_version":1,"entry":entry(&r.case_dirs[0],&r.base_dir)?}));
    }
    if !matches!(r.mode.as_str(), "build" | "write") {
        return Err("unknown manifest mode".into());
    }
    let mut entries = r
        .case_dirs
        .iter()
        .map(|case| entry(case, &r.base_dir))
        .collect::<Result<Vec<_>, _>>()?;
    entries.sort_by(|a, b| identity(a).as_str().cmp(&identity(b).as_str()));
    let mut counts = BTreeMap::new();
    for value in &entries {
        *counts
            .entry(
                identity(value)
                    .as_str()
                    .ok_or("invalid manifest identity")?,
            )
            .or_insert(0usize) += 1
    }
    let duplicates: Vec<_> = counts
        .into_iter()
        .filter(|(_, count)| *count > 1)
        .map(|(id, _)| id)
        .collect();
    if !duplicates.is_empty() {
        return Err(format!(
            "Wikidata-ID mehrfach im Manifest: {}",
            duplicates.join(", ")
        ));
    }
    let manifest = json!({"schema_version":1,"generator":{"name":"flussdiagramme","version":r.generator_version},"rivers":entries});
    if let Some(path) = &r.output_path {
        crate::artifact_json::write(path, &artifact_json(&manifest))?;
    }
    Ok(json!({"schema_version":1,"manifest":manifest}))
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}
