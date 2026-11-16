//! Exact GEOS clipping, browser rows and content-addressed static tile plans.
use crate::artifact_json::{encode, named_raw, object};
use crate::geos::{Context, Geometry};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::io::Read;

const INPUT_LIMIT: u64 = 512 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InputFile {
    path: std::path::PathBuf,
    bytes: u64,
    sha256: String,
}
impl InputFile {
    fn read(&self, limit: u64) -> Result<Value, String> {
        if !self.path.is_absolute() || self.bytes > limit {
            return Err("invalid tile input path/byte limit".into());
        }
        let metadata = std::fs::symlink_metadata(&self.path).map_err(|e| e.to_string())?;
        if !metadata.is_file() || metadata.len() != self.bytes {
            return Err("invalid tile input file/length".into());
        }
        let file = std::fs::File::open(&self.path).map_err(|e| e.to_string())?;
        if !file.metadata().map_err(|e| e.to_string())?.is_file() {
            return Err("invalid tile input file".into());
        }
        let mut content = Vec::new();
        file.take(limit + 1)
            .read_to_end(&mut content)
            .map_err(|e| e.to_string())?;
        if content.len() as u64 != self.bytes
            || format!("{:x}", Sha256::digest(&content)) != self.sha256
        {
            return Err("tile input length/hash mismatch".into());
        }
        serde_json::from_slice(&content).map_err(|e| e.to_string())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FileRequest {
    schema_version: u32,
    geos_library: String,
    geos_version: String,
    catalogue_file: InputFile,
    manifest_file: InputFile,
    output_dir: std::path::PathBuf,
    input_limit_bytes: u64,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Input {
    Inline(Request),
    Files(FileRequest),
}
impl Input {
    fn request(self) -> Result<Request, String> {
        match self {
            Self::Inline(request) => Ok(request),
            Self::Files(r) => {
                if r.schema_version != 112
                    || r.input_limit_bytes == 0
                    || r.input_limit_bytes > INPUT_LIMIT
                {
                    return Err("invalid tile file schema/limit".into());
                }
                Ok(Request {
                    schema_version: 53,
                    catalogue: r.catalogue_file.read(r.input_limit_bytes)?,
                    manifest: r.manifest_file.read(r.input_limit_bytes)?,
                    geos_library: r.geos_library,
                    geos_version: r.geos_version,
                    output_dir: r.output_dir,
                })
            }
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    geos_library: String,
    geos_version: String,
    catalogue: Value,
    manifest: Value,
    output_dir: std::path::PathBuf,
}
fn keep<'a>(
    ctx: &'a Context,
    g: &Geometry<'a>,
    areas: bool,
) -> Result<Option<Geometry<'a>>, String> {
    if g.empty()? {
        return Ok(None);
    }
    let kind = g.kind()?;
    if if areas {
        kind == 3 || kind == 6
    } else {
        kind == 1 || kind == 5
    } {
        return Ok(Some(g.clone_owned()?));
    }
    let mut parts = Vec::new();
    for child in g.parts()? {
        if let Some(part) = keep(ctx, &child, areas)? {
            if !areas && part.kind()? == 5 {
                parts.extend(part.parts()?);
            } else {
                parts.push(part);
            }
        }
    }
    if parts.is_empty() {
        return Ok(None);
    }
    let collection = ctx.collection(if areas { 7 } else { 5 }, &parts)?;
    Ok(Some(if areas {
        collection.union()?
    } else {
        collection
    }))
}
fn truth(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(v) => *v,
        Value::String(v) => !v.is_empty(),
        Value::Array(v) => !v.is_empty(),
        Value::Object(v) => !v.is_empty(),
        Value::Number(v) => v.as_f64() != Some(0.),
    }
}
fn required<'a>(v: &'a Value, key: &str) -> Result<&'a Value, String> {
    v.get(key)
        .ok_or_else(|| format!("missing catalogue field {key}"))
}
fn rows(manifest: &Value) -> Result<Vec<Value>, String> {
    let mut rows = Vec::new();
    for e in required(manifest, "rivers")?
        .as_array()
        .ok_or("invalid manifest rivers")?
    {
        let id = if truth(&e["river_id"]) {
            &e["river_id"]
        } else {
            required(e, "wikidata_id")?
        };
        let mut row = vec![
            id.clone(),
            required(e, "name")?.clone(),
            required(e, "osm_relation_ids")?.clone(),
            required(e, "osm_way_ids")?.clone(),
            required(e, "lawa_ids")?.clone(),
        ];
        let artifacts = &e["artifacts"];
        let default = format!(
            "rivers/{0}/{0}.svg",
            id.as_str().ok_or("invalid manifest identity")?
        );
        let path = if truth(&artifacts["river_json"]) {
            &artifacts["river_json"]
        } else {
            artifacts.get("svg").unwrap_or(&Value::Null)
        };
        let path = path.as_str().unwrap_or(&default);
        let parent = std::path::Path::new(path)
            .parent()
            .unwrap_or(std::path::Path::new("."));
        let normalized = parent.components().collect::<std::path::PathBuf>();
        let base = if normalized.as_os_str().is_empty() {
            ".".into()
        } else {
            normalized.to_string_lossy().into_owned()
        };
        let water = e["entity_kind"] == "waterbody";
        if base != format!("rivers/{}", id.as_str().unwrap()) || water {
            row.push(json!(base));
        }
        if water {
            row.push(json!("waterbody"));
            row.push(e.get("connected_river_ids").cloned().unwrap_or(json!([])));
            if truth(&e["diagram_available"]) && truth(&artifacts["svg"]) {
                row.push(json!(true));
            }
        }
        if let Some(name) = e["mouth_receiver_name"].as_str().filter(|name| !name.is_empty()) {
            row.resize(9, Value::Null);
            row.push(json!(name));
        }
        if let Some(way) = e["mouth_way_id"].as_i64() {
            row.resize(10, Value::Null);
            row.push(json!(way));
        }
        if let Some(names) = e["search_names"].as_array().filter(|names| !names.is_empty()) {
            row.resize(11, Value::Null);
            row.push(json!(names));
        }
        rows.push(json!(row));
    }
    Ok(rows)
}
fn feature_json(feature: &Value) -> String {
    let p = &feature["properties"];
    let mut keys = vec![
        "wikidata_id",
        "river_id",
        "name",
        "diagram_available",
        "osm_relation_ids",
    ];
    if p.get("entity_kind").is_some() {
        keys.extend(["entity_kind", "detail_available"]);
    }
    named_raw([
        ("type", encode(&feature["type"])),
        ("id", encode(&feature["id"])),
        ("properties", object(keys.into_iter().map(|k| (k, &p[k])))),
        ("bbox", encode(&feature["bbox"])),
        (
            "geometry",
            object([
                ("type", &feature["geometry"]["type"]),
                ("coordinates", &feature["geometry"]["coordinates"]),
            ]),
        ),
    ])
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 53 {
        return Err("invalid web catalogue schema".into());
    }
    let ctx = Context::new(&r.geos_library, &r.geos_version)?;
    let mut tiles: BTreeMap<(i64, i64), Vec<Value>> = BTreeMap::new();
    for f in required(&r.catalogue, "features")?
        .as_array()
        .ok_or("invalid catalogue features")?
    {
        if !truth(&f["geometry"]) || !truth(&f["bbox"]) {
            continue;
        }
        let geometry = ctx.read_geojson(&f["geometry"])?;
        if geometry.empty()? {
            continue;
        }
        let p = required(f, "properties")?;
        let mut properties = json!({"wikidata_id":p["wikidata_id"],"river_id":p["river_id"],"name":p["name"],"diagram_available":p["diagram_available"],"osm_relation_ids":p["osm_relation_ids"]});
        if truth(&p["entity_kind"]) {
            properties["entity_kind"] = p["entity_kind"].clone();
            properties["detail_available"] =
                p.get("detail_available").cloned().unwrap_or(json!(false));
        }
        let bbox = f["bbox"]
            .as_array()
            .filter(|b| b.len() == 4)
            .ok_or("invalid tile bbox")?;
        let mut grid = [0_i64; 4];
        for (i, b) in bbox.iter().enumerate() {
            let v = (b
                .as_f64()
                .filter(|v| v.is_finite())
                .ok_or("nonfinite tile bounds")?
                / 0.25)
                .floor();
            if !(-1e9..=1e9).contains(&v) {
                return Err("tile bounds outside supported grid".into());
            }
            grid[i] = v as i64;
        }
        for x in grid[0]..=grid[2] {
            for y in grid[1]..=grid[3] {
                let (w, s, e, n) = (
                    x as f64 * 0.25,
                    y as f64 * 0.25,
                    (x + 1) as f64 * 0.25,
                    (y + 1) as f64 * 0.25,
                );
                let cell = ctx.polygon(&[[e, s], [e, n], [w, n], [w, s], [e, s]])?;
                let clipped = geometry.intersection(&cell)?;
                if let Some(clipped) = keep(&ctx, &clipped, p["entity_kind"] == "waterbody")? {
                    tiles.entry((x,y)).or_default().push(json!({"type":"Feature","id":required(f,"id")?,"properties":properties,"bbox":clipped.bounds()?,"geometry":clipped.geojson()?}));
                }
            }
        }
    }
    let mut entries = Vec::new();
    let mut files = Vec::new();
    for ((x, y), features) in tiles {
        let content = named_raw([
            ("type", encode(&json!("FeatureCollection"))),
            (
                "features",
                format!(
                    "[{}]",
                    features
                        .iter()
                        .map(feature_json)
                        .collect::<Vec<_>>()
                        .join(",")
                ),
            ),
        ]);
        let hash = format!("{:x}", Sha256::digest(content.as_bytes()));
        let filename = format!("{x}_{y}-{}.geojson", &hash[..12]);
        crate::artifact_json::write(
            &r.output_dir.join("catalogue-tiles").join(&filename),
            &content,
        )?;
        entries.push(json!([x, y, filename]));
        files.push(json!({"filename":filename,"sha256":hash}));
    }
    let index = json!({"schema_version":1,"bbox":r.catalogue["bbox"],"tile_size":0.25,"tiles":entries,"rivers":rows(&r.manifest)?});
    let content = format!(
        "{}\n",
        object([
            ("schema_version", &index["schema_version"]),
            ("bbox", &index["bbox"]),
            ("tile_size", &index["tile_size"]),
            ("tiles", &index["tiles"]),
            ("rivers", &index["rivers"])
        ])
    );
    crate::artifact_json::write(&r.output_dir.join("web-index.json"), &content)?;
    Ok(json!({"schema_version":1,"index":index,"files":files}))
}
pub fn run() -> Result<Value, String> {
    let input: Input = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(input.request()?)
}

pub(crate) fn publish(request: Value) -> Result<Value, String> {
    let input: Input = serde_json::from_value(request).map_err(|e| e.to_string())?;
    build(input.request()?)
}
