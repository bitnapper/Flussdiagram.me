//! Exact GEOS clipping, browser rows and content-addressed static tile plans.
use crate::artifact_json::{encode, named_raw, object};
use crate::geos::{Context, Geometry};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::io::{Read, Seek, Write};
use std::path::Path;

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
fn index_row(e: &Value) -> Result<Value, String> {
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
        if truth(&e["diagram_available"])
            && (truth(&artifacts["svg"]) || artifacts["browser_diagram"] == true)
        {
            row.push(json!(true));
        }
    }
    if let Some(name) = e["mouth_receiver_name"]
        .as_str()
        .filter(|name| !name.is_empty())
    {
        row.resize(9, Value::Null);
        row.push(json!(name));
    }
    if let Some(way) = e["mouth_way_id"].as_i64() {
        row.resize(10, Value::Null);
        row.push(json!(way));
    }
    if let Some(names) = e["search_names"]
        .as_array()
        .filter(|names| !names.is_empty())
    {
        row.resize(11, Value::Null);
        row.push(json!(names));
    }
    Ok(Value::Array(row))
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
fn build(mut r: Request) -> Result<Value, String> {
    let features = r
        .catalogue
        .get_mut("features")
        .and_then(Value::as_array_mut)
        .ok_or("invalid catalogue features")?;
    let features = std::mem::take(features);
    let (tiles, files) = generate_tiles(
        &r,
        r.manifest["rivers"].as_array().is_some_and(|entries| {
            entries.iter().any(|e| {
                e["artifacts"]["river_json"]
                    .as_str()
                    .is_some_and(|s| s.ends_with(".gz"))
            })
        }),
        None,
        |emit| features.into_iter().try_for_each(emit),
    )?;
    let rivers = required(&r.manifest, "rivers")?
        .as_array()
        .ok_or("invalid manifest rivers")?
        .iter()
        .map(index_row)
        .collect::<Result<Vec<_>, _>>()?;
    let index = index_header(&r, tiles);
    write_index(&r.output_dir, None, &index, |emit| {
        rivers.iter().try_for_each(emit)
    })?;
    let mut index = index;
    index["rivers"] = Value::Array(rivers);
    Ok(json!({"schema_version":1,"index":index,"files":files}))
}

fn generate_tiles(
    r: &Request,
    compressed: bool,
    previous: Option<&Path>,
    visit: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
) -> Result<(Vec<Value>, Vec<Value>), String> {
    if r.schema_version != 53 {
        return Err("invalid web catalogue schema".into());
    }
    let ctx = Context::new(&r.geos_library, &r.geos_version)?;
    // Keep only paths in memory. Reopen on append to bound file descriptors
    // independently of the size of the grid. TempDir also cleans up on errors.
    let spool = tempfile::tempdir().map_err(|e| e.to_string())?;
    let mut tiles = BTreeMap::new();
    visit(&mut |feature| {
        let f = &feature;
        if !truth(&f["geometry"]) || !truth(&f["bbox"]) {
            return Ok(());
        }
        let geometry = ctx.read_geojson(&f["geometry"])?;
        if geometry.empty()? {
            return Ok(());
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
                    let fragment = feature_json(
                        &json!({"type":"Feature","id":required(f,"id")?,"properties":properties,"bbox":clipped.bounds()?,"geometry":clipped.geojson()?}),
                    );
                    let path = tiles
                        .entry((x, y))
                        .or_insert_with(|| spool.path().join(format!("{x}_{y}")));
                    let mut file = std::fs::OpenOptions::new()
                        .create(true)
                        .append(true)
                        .open(path)
                        .map_err(|e| e.to_string())?;
                    writeln!(file, "{fragment}").map_err(|e| e.to_string())?;
                }
            }
        }
        Ok(())
    })?;
    let mut entries = Vec::new();
    let mut files = Vec::new();
    for ((x, y), path) in tiles {
        let fragments = std::fs::read_to_string(&path).map_err(|e| e.to_string())?;
        std::fs::remove_file(path).map_err(|e| e.to_string())?;
        let content = named_raw([
            ("type", encode(&json!("FeatureCollection"))),
            (
                "features",
                format!("[{}]", fragments.trim_end_matches('\n').replace('\n', ",")),
            ),
        ]);
        let bytes = if compressed {
            crate::compressed::encode(content.as_bytes())?
        } else {
            content.into_bytes()
        };
        let hash = format!("{:x}", Sha256::digest(&bytes));
        let filename = format!(
            "{x}_{y}-{}.geojson{}",
            &hash[..12],
            if compressed { ".gz" } else { "" }
        );
        let dir = r.output_dir.join("catalogue-tiles");
        std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let target = dir.join(&filename);
        if !previous.is_some_and(|site| {
            crate::artifact_reuse::link(
                &site.join("catalogue-tiles").join(&filename),
                &target,
                bytes.len() as u64,
                bytes.as_slice(),
            )
        }) {
            std::fs::write(target, bytes).map_err(|e| e.to_string())?;
        }
        entries.push(json!([x, y, filename]));
        files.push(json!({"filename":filename,"sha256":hash}));
    }
    Ok((entries, files))
}

fn index_header(r: &Request, tiles: Vec<Value>) -> Value {
    json!({"schema_version":1,"bbox":r.catalogue["bbox"],"tile_size":0.25,"tiles":tiles})
}

// Keep the established key order and number formatting. Only commit the
// index once every row has been validated and written successfully.
fn write_index(
    dir: &Path,
    previous: Option<&Path>,
    index: &Value,
    rows: impl FnOnce(&mut dyn FnMut(&Value) -> Result<(), String>) -> Result<(), String>,
) -> Result<(), String> {
    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let mut builder = tempfile::Builder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        // Match ordinary public artifacts, subject to the process umask.
        builder.permissions(std::fs::Permissions::from_mode(0o666));
    }
    let mut tmp = builder.tempfile_in(dir).map_err(|e| e.to_string())?;
    {
        let mut out = std::io::BufWriter::new(&mut tmp);
        write!(
            out,
            "{{\"schema_version\":{},\"bbox\":{},\"tile_size\":{},\"tiles\":{},\"rivers\":[",
            encode(&index["schema_version"]),
            encode(&index["bbox"]),
            encode(&index["tile_size"]),
            encode(&index["tiles"])
        )
        .map_err(|e| e.to_string())?;
        let mut first = true;
        rows(&mut |row| {
            if !first {
                out.write_all(b",").map_err(|e| e.to_string())?;
            }
            first = false;
            out.write_all(encode(row).as_bytes())
                .map_err(|e| e.to_string())
        })?;
        out.write_all(b"]}\n")
            .and_then(|_| out.flush())
            .map_err(|e| e.to_string())?;
    }
    let target = dir.join("web-index.json");
    if let Some(site) = previous {
        let len = tmp.as_file().metadata().map_err(|e| e.to_string())?.len();
        tmp.rewind().map_err(|e| e.to_string())?;
        if crate::artifact_reuse::link(&site.join("web-index.json"), &target, len, &mut tmp) {
            return Ok(());
        }
    }
    tmp.persist(target).map_err(|e| e.to_string())?;
    Ok(())
}
pub fn run() -> Result<Value, String> {
    let input: Input = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(input.request()?)
}

pub(crate) fn publish(
    request: Value,
    compressed: bool,
    previous: Option<&Path>,
    features: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
    rivers: impl FnOnce(&mut dyn FnMut(Value) -> Result<(), String>) -> Result<(), String>,
) -> Result<usize, String> {
    let r: Request = serde_json::from_value(request).map_err(|e| e.to_string())?;
    let (tiles, files) = generate_tiles(&r, compressed, previous, features)?;
    let count = files.len();
    drop(files);
    write_index(&r.output_dir, previous, &index_header(&r, tiles), |emit| {
        rivers(&mut |entry| emit(&index_row(&entry)?))
    })?;
    Ok(count)
}

#[test]
fn streamed_index_commits_only_complete_rows() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("web-index.json");
    let header = json!({"schema_version":1,"bbox":null,"tile_size":0.25,"tiles":[]});
    write_index(dir.path(), None, &header, |_| Ok(())).unwrap();
    let empty = std::fs::read_to_string(&path).unwrap();
    assert_eq!(
        empty,
        "{\"schema_version\":1,\"bbox\":null,\"tile_size\":0.25,\"tiles\":[],\"rivers\":[]}\n"
    );
    let first = json!(["Q1", "Öker", [], [], []]);
    let second = json!(["Q2", "Main", [7], [], []]);
    assert!(write_index(dir.path(), None, &header, |emit| {
        emit(&first)?;
        emit(&index_row(&json!({}))?)
    })
    .is_err());
    assert_eq!(std::fs::read_to_string(&path).unwrap(), empty);
    assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 1);
    write_index(dir.path(), None, &header, |emit| {
        emit(&first)?;
        emit(&second)
    })
    .unwrap();
    let content = std::fs::read_to_string(&path).unwrap();
    assert_eq!(
        content,
        empty.replace(
            "\"rivers\":[]",
            &format!("\"rivers\":[{},{}]", encode(&first), encode(&second))
        )
    );
}
