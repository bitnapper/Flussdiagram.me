//! Finalize a validated waterbody plan from published river files in one job.
//! All output stays in a private staging tree until Python validates the reply.
use crate::{area_json::Node, geos::Context};
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    io::Read,
    path::{Component, Path, PathBuf},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    #[serde(default)]
    diagnostics: bool,
    schema_version: u32,
    prepared_json: String,
    catalogue_json: String,
    manifest_json: String,
    source_root: PathBuf,
    staging_root: PathBuf,
    input_limit_bytes: u64,
    output_limit_bytes: u64,
    standalone_svg: bool,
    geos_library: String,
    geos_version: String,
}
fn parse(text: &str) -> Result<Node, String> {
    let raw: &RawValue = serde_json::from_str(text).map_err(|e| e.to_string())?;
    Node::parse(raw)
}
fn field<'a>(node: &'a Node, name: &str) -> Result<&'a Node, String> {
    node.get(name)
        .ok_or_else(|| format!("missing publication field {name}"))
}
fn value(node: &Node) -> Result<Value, String> {
    serde_json::from_str(&node.encode()).map_err(|e| e.to_string())
}
// Node preserves large opaque integer literals. The former complete Value
// conversion rejected numbers outside serde_json's numeric range even in unused
// fallbacks; retain that validation without allocating a second geometry tree.
fn validate_fallback_numbers(node: &Node) -> Result<(), String> {
    match node {
        Node::Object(fields) => {
            for (_, value) in fields {
                validate_fallback_numbers(value)?;
            }
        }
        Node::Array(values) => {
            for value in values {
                validate_fallback_numbers(value)?;
            }
        }
        Node::Scalar(text) if text.starts_with('-') || text.as_bytes()[0].is_ascii_digit() => {
            serde_json::from_str::<serde_json::Number>(text).map_err(|e| e.to_string())?;
        }
        _ => {}
    }
    Ok(())
}
fn scalar(v: Value) -> Result<Node, String> {
    parse(&v.to_string())
}
fn text(node: &Node) -> Result<String, String> {
    value(node)?
        .as_str()
        .map(str::to_owned)
        .ok_or("expected publication string".into())
}
fn push(node: &mut Node, item: Node) -> Result<(), String> {
    let Node::Array(items) = node else {
        return Err("expected publication array".into());
    };
    items.push(item);
    Ok(())
}
fn object(fields: &[(&str, Value)]) -> Result<Node, String> {
    Ok(Node::Object(
        fields
            .iter()
            .map(|(k, v)| Ok(((*k).into(), scalar(v.clone())?)))
            .collect::<Result<_, String>>()?,
    ))
}
fn identity(id: &str) -> bool {
    if let Some(digits) = id.strip_prefix('Q') {
        !digits.is_empty() && !digits.starts_with('0') && digits.bytes().all(|b| b.is_ascii_digit())
    } else if let Some(digits) = id.strip_prefix(['R', 'W']) {
        let digits = digits.strip_prefix('-').unwrap_or(digits);
        !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit())
    } else {
        false
    }
}
// Follow symlinks before interpreting '..', including in missing paths.
fn resolve(path: &Path, depth: usize) -> Result<PathBuf, String> {
    if depth > 40 {
        return Err("publication artifact symlink loop".into());
    }
    let parts: Vec<_> = path.components().collect();
    let mut result = PathBuf::new();
    for (i, part) in parts.iter().enumerate() {
        match part {
            Component::ParentDir => {
                result.pop();
            }
            Component::CurDir => {}
            _ => result.push(part.as_os_str()),
        }
        if std::fs::symlink_metadata(&result).is_ok_and(|m| m.file_type().is_symlink()) {
            let target = std::fs::read_link(&result).map_err(|e| e.to_string())?;
            let mut next = result.parent().unwrap_or(Path::new("/")).join(target);
            for part in &parts[i + 1..] {
                next.push(part.as_os_str());
            }
            return resolve(&next, depth + 1);
        }
    }
    Ok(result)
}
fn artifact(root: &Path, relative: &str) -> Result<PathBuf, String> {
    let path = resolve(&root.join(relative), 0)?;
    if !path.starts_with(root) {
        return Err("river artifact outside publication root".into());
    }
    Ok(path)
}
enum ReadArtifact {
    Missing,
    Invalid,
    Value(Value),
}
// Python loads these tokens, but its finite native transport rejects them.
fn nonfinite_json(content: &str) -> bool {
    let bytes = content.as_bytes();
    let mut out = Vec::new();
    let (mut quoted, mut escaped, mut found) = (false, false, false);
    let mut i = 0;
    while i < bytes.len() {
        let b = bytes[i];
        if quoted {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                quoted = false;
            }
        } else if b == b'"' {
            quoted = true;
        } else if let Some(token) = [b"-Infinity".as_slice(), b"Infinity", b"NaN"]
            .into_iter()
            .find(|t| bytes[i..].starts_with(t))
        {
            out.extend_from_slice(b"null");
            i += token.len();
            found = true;
            continue;
        }
        out.push(b);
        i += 1;
    }
    found && serde_json::from_slice::<Value>(&out).is_ok()
}
fn decode_content(content: &str) -> ReadArtifact {
    match serde_json::from_str(content) {
        Ok(v) => ReadArtifact::Value(v),
        Err(e)
            if e.is_data()
                || e.to_string().contains("number out of range")
                || e.to_string().contains("unicode code point")
                || e.to_string().contains("lone leading surrogate")
                || e.to_string().contains("unexpected end of hex escape")
                || nonfinite_json(content) =>
        {
            ReadArtifact::Invalid
        }
        Err(_) => ReadArtifact::Missing,
    }
}
fn read(root: &Path, relative: &str, limit: u64) -> Result<ReadArtifact, String> {
    let path = artifact(root, relative)?;
    let file = match std::fs::File::open(path) {
        Ok(f) => f,
        Err(_) => return Ok(ReadArtifact::Missing),
    };
    if relative.ends_with(".gz") {
        let bytes = crate::compressed::decode(file, limit)?;
        return Ok(decode_content(
            std::str::from_utf8(&bytes).map_err(|e| e.to_string())?,
        ));
    }
    let mut content = String::new();
    match file.take(limit + 1).read_to_string(&mut content) {
        Ok(_) => {}
        Err(e) if e.kind() == std::io::ErrorKind::InvalidData => return Err(e.to_string()),
        Err(_) => return Ok(ReadArtifact::Missing),
    }
    if content.len() as u64 > limit {
        return Err("river artifact input byte limit exceeded".into());
    }
    Ok(decode_content(&content))
}
fn fallback_geojson(fallback: &Value) -> Value {
    let parts = match fallback["type"].as_str() {
        Some("LineString") => vec![fallback.clone()],
        Some("MultiLineString") => fallback["coordinates"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|c| json!({"type":"LineString","coordinates":c}))
            .collect(),
        _ => Vec::new(),
    };
    json!({"features":parts.into_iter().map(|g|json!({"properties":{"feature_type":"main_stem"},"geometry":g})).collect::<Vec<_>>()})
}
fn ordered_ports(ports: &Value) -> Result<Node, String> {
    Ok(Node::Array(
        ports
            .as_array()
            .ok_or("invalid publication ports")?
            .iter()
            .map(|p| {
                object(&[
                    ("river_id", p["river_id"].clone()),
                    ("name", p["name"].clone()),
                    ("direction", p["direction"].clone()),
                    ("evidence", p["evidence"].clone()),
                    ("lon", p["lon"].clone()),
                    ("lat", p["lat"].clone()),
                    ("shore_order", p["shore_order"].clone()),
                ])
            })
            .collect::<Result<_, _>>()?,
    ))
}
struct Outputs<'a> {
    root: &'a Path,
    limit: u64,
    files: Vec<Value>,
    previous: Option<&'a Path>,
}
impl Outputs<'_> {
    fn write(&mut self, path: &str, content: &str) -> Result<(), String> {
        if content.len() as u64 > self.limit {
            return Err("publication output byte limit exceeded".into());
        }
        let target = self.root.join(path);
        std::fs::create_dir_all(target.parent().ok_or("invalid publication path")?)
            .map_err(|e| e.to_string())?;
        use std::io::Write;
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(target)
            .map_err(|e| e.to_string())?;
        let compressed;
        let bytes = if path.ends_with(".gz") {
            compressed = crate::compressed::encode(content.as_bytes())?;
            compressed.as_slice()
        } else {
            content.as_bytes()
        };
        file.write_all(bytes).map_err(|e| e.to_string())?;
        if let Some(previous) = self
            .previous
            .filter(|_| path.ends_with("/waterbody.json.gz"))
        {
            crate::artifact_reuse::preserve_stamp_from_bytes(&previous.join(path), &file, bytes);
        }
        self.files.push(
            json!({"path":path,"bytes":bytes.len(),"sha256":format!("{:x}",Sha256::digest(bytes))}),
        );
        Ok(())
    }
    fn json(&mut self, path: &str, node: &Node) -> Result<(), String> {
        self.write(path, &(node.encode() + "\n"))
    }
}
pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(r, None)
}

// Records are sorted by ID. Within one ID the writer can emit SVG before
// GeoJSON, so order that small group like the snapshot directory walk.
#[derive(Default)]
pub(crate) struct FileDigest(Sha256);

impl FileDigest {
    pub(crate) fn push(&mut self, ack: &Value) -> Result<(), String> {
        serde_json::to_writer(&mut self.0, ack).map_err(|e| e.to_string())?;
        self.0.update(b"\n");
        Ok(())
    }

    fn drain_group(&mut self, files: &mut Vec<Value>) -> Result<(), String> {
        files.sort_unstable_by(|a, b| a["path"].as_str().cmp(&b["path"].as_str()));
        for ack in files.drain(..) {
            self.push(&ack)?;
        }
        Ok(())
    }

    pub(crate) fn finish(self) -> [u8; 32] {
        self.0.finalize().into()
    }
}

pub(crate) struct NativeOptions {
    pub shared_styles: bool,
    pub browser: bool,
    pub incremental: bool,
}

/// Reuse the same publisher inside the direct build without a worker roundtrip.
struct NativePlan<'a> {
    options: NativeOptions,
    digest: &'a mut FileDigest,
    count: usize,
    fallback: &'a crate::connected_waterbodies::CompactGeometry,
    next: &'a mut dyn FnMut() -> Result<String, String>,
    emit_entry: &'a mut dyn FnMut(&str) -> Result<(), String>,
}

pub(crate) fn publish(
    value: Value,
    count: usize,
    fallback: &crate::connected_waterbodies::CompactGeometry,
    options: NativeOptions,
    mut next: impl FnMut() -> Result<String, String>,
    mut emit_entry: impl FnMut(&str) -> Result<(), String>,
) -> Result<[u8; 32], String> {
    let mut digest = FileDigest::default();
    build(
        serde_json::from_value(value).map_err(|e| e.to_string())?,
        Some(NativePlan {
            options,
            digest: &mut digest,
            count,
            fallback,
            next: &mut next,
            emit_entry: &mut emit_entry,
        }),
    )?;
    Ok(digest.finish())
}

fn build(r: Request, mut native: Option<NativePlan<'_>>) -> Result<Value, String> {
    let parse_started = std::time::Instant::now();
    let parse_phase = r
        .diagnostics
        .then(|| crate::worker_protocol::FinalizationPhase::start("waterbody_parse"));
    if r.schema_version != 111
        || [r.input_limit_bytes, r.output_limit_bytes]
            .iter()
            .any(|n| *n == 0 || *n == u64::MAX)
    {
        return Err("invalid waterbody publication request".into());
    }
    let source = r.source_root.canonicalize().map_err(|e| e.to_string())?;
    let staging = r.staging_root.canonicalize().map_err(|e| e.to_string())?;
    if staging == source
        || !staging.starts_with(&source)
        || std::fs::read_dir(&staging)
            .map_err(|e| e.to_string())?
            .next()
            .is_some()
    {
        return Err(
            "publication staging must be an empty private directory below source root".into(),
        );
    }
    let prepared = if native.is_some() {
        parse(r#"{"records":[],"fallback":{},"findings":[]}"#)?
    } else {
        parse(&r.prepared_json)?
    };
    drop(r.prepared_json);
    let mut catalogue = parse(&r.catalogue_json)?;
    drop(r.catalogue_json);
    let mut manifest = parse(&r.manifest_json)?;
    drop(r.manifest_json);
    let records = field(&prepared, "records")?.array()?;
    // Index borrowed geometries without serializing and parsing the entire
    // regional fallback map into a second JSON tree. Lookup remains O(1).
    let fallback_node = field(&prepared, "fallback")?;
    validate_fallback_numbers(fallback_node)?;
    let fallback: HashMap<&str, &Node> = match fallback_node {
        Node::Object(fields) => fields
            .iter()
            .map(|(key, node)| (key.as_str(), node))
            .collect(),
        _ => HashMap::new(),
    };
    field(&prepared, "findings")?.array()?;
    let mut entries = HashMap::new();
    for e in field(&manifest, "rivers")?.array()? {
        let id = e
            .get("river_id")
            .filter(|v| value(v).is_ok_and(|v| v.as_str().is_some_and(|s| !s.is_empty())))
            .or_else(|| e.get("wikidata_id"))
            .ok_or("missing manifest identity")?;
        entries.insert(text(id)?, e.clone());
    }
    let ctx = Context::new(&r.geos_library, &r.geos_version)?;
    let temp = tempfile::Builder::new()
        .prefix(".publication-")
        .tempdir_in(&staging)
        .map_err(|e| e.to_string())?;
    let mut out = Outputs {
        root: temp.path(),
        limit: r.output_limit_bytes,
        files: Vec::new(),
        previous: native
            .as_ref()
            .filter(|p| p.options.incremental)
            .map(|_| source.as_path()),
    };
    let mut diagrams = Vec::new();
    let mut remove = Vec::new();
    let mut previous = None;
    let parse_seconds = parse_started.elapsed().as_secs_f64();
    if let Some(phase) = parse_phase {
        phase.complete();
    }
    let mut read_seconds = 0.;
    let mut ports_seconds = 0.;
    let mut write_seconds = 0.;
    let mut connections = 0usize;
    let count = native.as_ref().map_or(records.len(), |p| p.count);
    let mut records = records.iter();
    for _ in 0..count {
        let decoded;
        let record = if let Some(plan) = native.as_mut() {
            decoded = parse(&(plan.next)()?)?;
            &decoded
        } else {
            records
                .next()
                .ok_or("missing publication waterbody record")?
        };
        let mut model = field(record, "model")?.clone();
        let feature = field(record, "feature")?;
        let geojson = field(record, "geojson")?;
        let id = text(field(&model, "river_id")?)?;
        if !identity(&id) || previous.as_ref().is_some_and(|p| p >= &id) {
            return Err("invalid publication waterbody identity/order".into());
        }
        previous = Some(id.clone());
        if text(field(feature, "id")?)? != id {
            return Err("waterbody feature identity mismatch".into());
        }
        let ports_started = std::time::Instant::now();
        let mut input_time = std::time::Duration::ZERO;
        let mut unavailable = Vec::new();
        let rivers = field(&model, "connections")?.array()?.iter().map(|c| {
            let read_started = std::time::Instant::now();
            connections += 1;
            let connection = value(c)?;
            let river_id = connection["river_id"]
                .as_str()
                .ok_or("invalid connection identity")?;
            if !identity(river_id) {
                return Err("invalid connection identity".into());
            }
            let artifacts = entries.get(river_id).and_then(|e| e.get("artifacts"));
            if artifacts.is_some_and(|a| !matches!(a, Node::Object(_))) {
                return Err("invalid manifest artifact map".into());
            }
            let path = |key: &str, default: String| -> Result<String, String> {
                artifacts
                    .and_then(|a| a.get(key))
                    .map(text)
                    .unwrap_or(Ok(default))
            };
            let river_path = if native.as_ref().is_some_and(|p| p.options.browser) {
                format!("rivers/{river_id}/river.json.gz")
            } else {
                path("river_json", format!("rivers/{river_id}/river.json"))?
            };
            let river = read(&source, &river_path, r.input_limit_bytes)?;
            let pair = match river {
                ReadArtifact::Missing => None,
                ReadArtifact::Value(mut m)
                    if native.as_ref().is_some_and(|p| p.options.browser) =>
                {
                    let geometry = m
                        .as_object_mut()
                        .and_then(|o| o.remove("geojson"))
                        .ok_or("missing bundled river geometry")?;
                    Some((m, geometry))
                }
                river => {
                    let geo_path = if native.is_some() {
                        format!("rivers/{river_id}/river.geojson")
                    } else {
                        path("geojson", format!("rivers/{river_id}/{river_id}.geojson"))?
                    };
                    match (river, read(&source, &geo_path, r.input_limit_bytes)?) {
                        (_, ReadArtifact::Missing) => None,
                        (ReadArtifact::Value(m), ReadArtifact::Value(g)) => Some((m, g)),
                        _ => {
                            return Err(
                                "river artifact violates finite Unicode JSON contract".into()
                            )
                        }
                    }
                }
            };
            let fallback_geometry = if let Some(plan) = &native {
                plan.fallback.get(river_id)?.unwrap_or(Value::Null)
            } else {
                fallback
                    .get(river_id)
                    .map(|node| value(node))
                    .transpose()?
                    .unwrap_or(Value::Null)
            };
            let (river, geo) = pair.unwrap_or_else(|| {
                unavailable.push(river_id.to_owned());
                (json!({}), fallback_geojson(&fallback_geometry))
            });
            let mut input = json!({});
            input["connection"] = connection;
            input["model"] = river;
            input["geojson"] = geo;
            input["fallback"] = fallback_geometry;
            input_time += read_started.elapsed();
            Ok(input)
        });
        let model_value = value(&model)?;
        let names = crate::manifest::osm_search_names(&model_value);
        let search_names = (!names.is_empty()).then(|| json!(names));
        let connections = model_value["connections"].clone();
        let result = crate::connected_waterbodies::publication_ports(
            model_value,
            value(field(feature, "geometry")?)?,
            rivers,
            &ctx,
        )?;
        read_seconds += input_time.as_secs_f64();
        ports_seconds += (ports_started.elapsed() - input_time).as_secs_f64();
        let write_started = std::time::Instant::now();
        let data = &result["data"];
        let mut diagram = object(&[("kind", json!("radial"))])?;
        diagram.set("ports".into(), ordered_ports(&data["ports"])?)?;
        diagram.set(
            "primary_outflow_id".into(),
            scalar(result["primary"].clone())?,
        )?;
        diagram.set(
            "primary_selection".into(),
            scalar(result["reason"].clone())?,
        )?;
        diagram.set(
            "unavailable_river_artifacts".into(),
            scalar(json!(unavailable))?,
        )?;
        let browser = native.as_ref().is_some_and(|p| p.options.browser);
        if browser {
            diagram.set("center".into(), scalar(data["center"].clone())?)?;
        }
        model.set("diagram".into(), diagram)?;
        let base = format!("waterbodies/{id}");
        let svg = format!("{base}/{id}.svg");
        if !browser {
            out.write(
                &svg,
                &crate::radial_svg::publication_svg(
                    data,
                    &result["primary"],
                    true,
                    native.as_ref().is_some_and(|p| p.options.shared_styles),
                )?,
            )?;
        }
        let standalone = format!("{base}/{id}-standalone.svg");
        if r.standalone_svg {
            out.write(
                &standalone,
                &crate::radial_svg::publication_svg(data, &result["primary"], false, false)?,
            )?;
        } else if native.is_none() {
            remove.push(standalone.clone());
        }
        let model_path = format!("{base}/waterbody.json{}", if browser { ".gz" } else { "" });
        let geo_path = format!("{base}/{id}.geojson");
        if browser {
            model.set("geojson".into(), geojson.clone())?;
        } else {
            out.json(&geo_path, geojson)?;
        }
        out.json(&model_path, &model)?;
        let mut entry = field(feature, "properties")?.clone();
        entry.set("bbox".into(), field(feature, "bbox")?.clone())?;
        entry.set("lawa_ids".into(), scalar(json!([]))?)?;
        let connection_ids = field(&model, "connections")?
            .array()?
            .iter()
            .map(|c| text(field(c, "river_id")?))
            .collect::<Result<Vec<_>, _>>()?;
        entry.set("connected_river_ids".into(), scalar(json!(connection_ids))?)?;
        let mut artifacts = object(&[("river_json", json!(model_path))])?;
        if !browser {
            artifacts.set("geojson".into(), scalar(json!(geo_path))?)?;
            artifacts.set("svg".into(), scalar(json!(svg))?)?;
        }
        if r.standalone_svg {
            artifacts.set("standalone_svg".into(), scalar(json!(standalone))?)?;
        }
        entry.set("artifacts".into(), artifacts)?;
        if let Some(primary) = result["primary"].as_str() {
            if let Some(receiver) = connections
                .as_array()
                .into_iter()
                .flatten()
                .find(|connection| connection["river_id"].as_str() == Some(primary))
                .and_then(|connection| connection["name"].as_str())
                .filter(|name| !name.is_empty())
            {
                entry.set("mouth_receiver_name".into(), scalar(json!(receiver))?)?;
            }
        }
        if let Some(names) = search_names {
            entry.set("search_names".into(), scalar(names)?)?;
        }
        if let Some(plan) = native.as_mut() {
            // The native index consumes each completed entry immediately.
            (plan.emit_entry)(&entry.encode())?;
            plan.digest.drain_group(&mut out.files)?;
        } else {
            push(
                manifest
                    .get_mut("rivers")
                    .ok_or("missing manifest rivers")?,
                entry,
            )?;
            push(
                catalogue
                    .get_mut("features")
                    .ok_or("missing catalogue features")?,
                feature.clone(),
            )?;
            diagrams.push(json!({"river_id":id,"data":data,"primary":result["primary"],"reason":result["reason"],"unavailable":unavailable}));
        }
        write_seconds += write_started.elapsed().as_secs_f64();
    }
    let write_started = std::time::Instant::now();
    if native.is_none() {
        out.json("manifest.json", &manifest)?;
    }
    if native.is_none() && count > 0 {
        let bounds = field(&catalogue, "features")?
            .array()?
            .iter()
            .filter_map(|f| f.get("bbox"))
            .filter(|b| !matches!(b,Node::Array(v) if v.is_empty()))
            .map(|b| b.array())
            .collect::<Result<Vec<_>, _>>()?;
        let mut bbox = Vec::new();
        for axis in 0..4 {
            let mut best: Option<(f64, Node)> = None;
            for b in &bounds {
                let n = b.get(axis).ok_or("invalid catalogue bbox")?;
                let number = value(n)?
                    .as_f64()
                    .filter(|n| n.is_finite())
                    .ok_or("invalid catalogue bbox number")?;
                if best.as_ref().is_none_or(|(old, _)| {
                    if axis < 2 {
                        number < *old
                    } else {
                        number > *old
                    }
                }) {
                    best = Some((number, n.clone()));
                }
            }
            bbox.push(best.ok_or("missing catalogue bounds")?.1);
        }
        catalogue.set("bbox".into(), Node::Array(bbox))?;
        out.json("catalogue.geojson", &catalogue)?;
    }
    let files = std::mem::take(&mut out.files);
    std::fs::rename(temp.path(), staging.join("result")).map_err(|e| e.to_string())?;
    write_seconds += write_started.elapsed().as_secs_f64();
    if r.diagnostics {
        eprintln!(
            "Rust: waterbody publication timing {}",
            json!({
            "parse_validate_seconds":parse_seconds,"river_inputs_seconds":read_seconds,
            "ports_seconds":ports_seconds,"output_seconds":write_seconds,
            "waterbodies":count,"connections":connections})
        );
    }
    let mut result = json!({"schema_version":111,"count":count,"remove":remove});
    result["files"] = Value::Array(files);
    result["diagrams"] = Value::Array(diagrams);
    Ok(result)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn finite_contract_errors_are_not_missing_artifacts() {
        for content in [
            r#"{"x":NaN}"#,
            r#"{"x":Infinity}"#,
            r#"{"x":-Infinity}"#,
            r#"{"x":1e999}"#,
            r#"{"x":"\ud800"}"#,
        ] {
            assert!(
                matches!(decode_content(content), ReadArtifact::Invalid),
                "{content}"
            );
        }
        assert!(matches!(
            decode_content(r#"{"x":"NaN and Infinity"}"#),
            ReadArtifact::Value(_)
        ));
        assert!(matches!(
            decode_content(r#"{"x":NaN,}"#),
            ReadArtifact::Missing
        ));
        assert!(matches!(decode_content("{"), ReadArtifact::Missing));
    }
    #[test]
    fn identity_cannot_be_a_path() {
        for id in ["Q1", "R-20", "W0"] {
            assert!(identity(id));
        }
        for id in ["Q0", "../Q1", "R1/../../x", "W", "Q١"] {
            assert!(!identity(id));
        }
    }
    #[cfg(unix)]
    #[test]
    fn containment_follows_links_before_parent_components() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path().join("root");
        std::fs::create_dir_all(root.join("inside")).unwrap();
        // Production canonicalizes the publication root before artifact
        // resolution. On macOS the temporary directory can use /var.
        let root = root.canonicalize().unwrap();
        std::os::unix::fs::symlink(dir.path(), root.join("outside")).unwrap();
        assert!(artifact(&root, "outside/missing.json").is_err());
        assert_eq!(
            artifact(&root, "inside/../missing.json").unwrap(),
            root.join("missing.json")
        );
    }
}
