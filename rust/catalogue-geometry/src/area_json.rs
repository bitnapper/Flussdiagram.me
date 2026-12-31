//! Patch the published model file without transferring its complete contents.
use serde::de::{MapAccess, Visitor};
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};
use sha2::{Digest, Sha256};
use std::io::Read;

struct RawObject<'a>(Vec<(String, &'a RawValue)>);
impl<'de> Deserialize<'de> for RawObject<'de> {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct ObjectVisitor;
        impl<'de> Visitor<'de> for ObjectVisitor {
            type Value = RawObject<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut fields = Vec::new();
                while let Some(pair) = map.next_entry()? {
                    fields.push(pair);
                }
                Ok(RawObject(fields))
            }
        }
        d.deserialize_map(ObjectVisitor)
    }
}
#[derive(Clone)]
pub(crate) enum Node {
    Object(Vec<(String, Node)>),
    Array(Vec<Node>),
    Scalar(String),
}
impl Node {
    pub(crate) fn parse(raw: &RawValue) -> Result<Self, String> {
        let text = raw.get();
        Ok(match text.as_bytes()[0] {
            b'{' => {
                let raw: RawObject<'_> = serde_json::from_str(text).map_err(|e| e.to_string())?;
                let mut node = Self::Object(Vec::new());
                for (key, value) in raw.0 {
                    node.set(key, Self::parse(value)?)?;
                }
                node
            }
            b'[' => {
                let values: Vec<&RawValue> =
                    serde_json::from_str(text).map_err(|e| e.to_string())?;
                Self::Array(
                    values
                        .into_iter()
                        .map(Self::parse)
                        .collect::<Result<_, _>>()?,
                )
            }
            _ => {
                let mut encoded = String::new();
                crate::artifact_json::encode_raw(raw, &mut encoded)?;
                Self::Scalar(encoded)
            }
        })
    }
    pub(crate) fn get(&self, key: &str) -> Option<&Self> {
        match self {
            Self::Object(fields) => fields.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    pub(crate) fn get_mut(&mut self, key: &str) -> Option<&mut Self> {
        match self {
            Self::Object(fields) => fields.iter_mut().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    pub(crate) fn set(&mut self, key: String, value: Self) -> Result<(), String> {
        let Self::Object(fields) = self else {
            return Err("area JSON requires an object".into());
        };
        if let Some((_, old)) = fields.iter_mut().find(|(k, _)| *k == key) {
            *old = value;
        } else {
            fields.push((key, value));
        }
        Ok(())
    }
    pub(crate) fn array(&self) -> Result<&[Self], String> {
        match self {
            Self::Array(values) => Ok(values),
            _ => Err("area JSON requires an array".into()),
        }
    }
    pub(crate) fn encode(&self) -> String {
        match self {
            Self::Object(fields) => crate::artifact_json::named_raw(
                fields.iter().map(|(k, v)| (k.as_str(), v.encode())),
            ),
            Self::Array(values) => format!(
                "[{}]",
                values
                    .iter()
                    .map(Self::encode)
                    .collect::<Vec<_>>()
                    .join(",")
            ),
            Self::Scalar(text) => text.clone(),
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    output_path: std::path::PathBuf,
    input_limit_bytes: u64,
    areas_json: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Areas<'a> {
    #[serde(borrow)]
    traversed_areas: &'a RawValue,
    #[serde(borrow)]
    junction_areas: Vec<&'a RawValue>,
}
fn read_content(
    input_path: &std::path::Path,
    limit: u64,
    river_id: &str,
) -> Result<String, String> {
    if river_id.is_empty() || river_id.len() > 256 || limit == 0 || limit == u64::MAX {
        return Err("invalid area JSON file request".into());
    }
    if input_path.extension().is_some_and(|ext| ext == "gz") {
        return String::from_utf8(crate::compressed::read(input_path, limit)?)
            .map_err(|e| e.to_string());
    }
    let mut content = String::new();
    std::fs::File::open(input_path)
        .map_err(|e| e.to_string())?
        .take(limit + 1)
        .read_to_string(&mut content)
        .map_err(|e| e.to_string())?;
    if content.len() as u64 > limit {
        return Err("area JSON input byte limit exceeded".into());
    }
    Ok(content)
}
fn read_model(
    input_path: &std::path::Path,
    limit: u64,
    river_id: &str,
) -> Result<(Node, String), String> {
    let content = read_content(input_path, limit, river_id)?;
    let raw: &RawValue = serde_json::from_str(&content).map_err(|e| e.to_string())?;
    let model = Node::parse(raw)?;
    let id = if river_id.starts_with(['R', 'W']) {
        "river_id"
    } else {
        "wikidata_id"
    };
    let expected = Node::Scalar(serde_json::to_string(&river_id).map_err(|e| e.to_string())?);
    if model.get(id).map(Node::encode) != Some(expected.encode())
        || (id == "river_id" && model.get("wikidata_id").map(Node::encode) != Some("null".into()))
    {
        return Err("area JSON river identity mismatch".into());
    }
    Ok((model, format!("{:x}", Sha256::digest(content.as_bytes()))))
}

/// Borrow only identity/path fields; publication does not need a complete model tree.
pub(crate) fn publication_main_nodes(
    input_path: &std::path::Path,
    limit: u64,
    river_id: &str,
) -> Result<Vec<i64>, String> {
    let content = read_content(input_path, limit, river_id)?;
    let fields: RawObject<'_> = serde_json::from_str(&content).map_err(|e| e.to_string())?;
    // Match Python JSON duplicate-field semantics: the last value wins.
    let get = |key| {
        fields
            .0
            .iter()
            .rev()
            .find(|(k, _)| k == key)
            .map(|(_, v)| *v)
    };
    let id_key = if river_id.starts_with(['R', 'W']) {
        "river_id"
    } else {
        "wikidata_id"
    };
    let identity: String = serde_json::from_str(
        get(id_key)
            .ok_or("missing publication river identity")?
            .get(),
    )
    .map_err(|e| e.to_string())?;
    if identity != river_id
        || (id_key == "river_id" && get("wikidata_id").map(RawValue::get) != Some("null"))
    {
        return Err("publication model identity mismatch".into());
    }
    let values: Vec<&RawValue> = serde_json::from_str(
        get("main_path")
            .ok_or("missing publication main path")?
            .get(),
    )
    .map_err(|e| e.to_string())?;
    values
        .into_iter()
        .map(|raw| {
            let mut text = String::new();
            crate::artifact_json::encode_raw(raw, &mut text)?;
            text.parse::<i64>()
                .map_err(|_| "publication main path requires i64 integer node IDs".to_owned())
        })
        .collect()
}
fn patch(model: Node, areas_json: &str) -> Result<String, String> {
    let areas: Areas<'_> = serde_json::from_str(areas_json).map_err(|e| e.to_string())?;
    let traversed = Node::parse(areas.traversed_areas)?;
    traversed.array()?;
    let junctions = areas
        .junction_areas
        .into_iter()
        .map(|v| {
            let n = Node::parse(v)?;
            n.array()?;
            Ok(n)
        })
        .collect::<Result<Vec<_>, String>>()?;
    patch_areas(model, traversed, junctions)
}
fn patch_areas(mut model: Node, traversed: Node, junctions: Vec<Node>) -> Result<String, String> {
    if model.get("metadata").is_none() {
        model.set("metadata".into(), Node::Object(Vec::new()))?;
    }
    model
        .get_mut("metadata")
        .unwrap()
        .set("traversed_areas".into(), traversed)?;
    match model.get_mut("branches") {
        Some(Node::Array(branches)) if branches.len() == junctions.len() => {
            for (branch, areas) in branches.iter_mut().zip(junctions) {
                branch.set("junction_areas".into(), areas)?;
            }
        }
        None if junctions.is_empty() => {}
        _ => return Err("area JSON branch count or type mismatch".into()),
    }
    Ok(model.encode())
}

pub fn run() -> Result<Value, String> {
    let r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 98 || r.input_path == r.output_path {
        return Err("invalid area JSON request".into());
    }
    let (model, _) = read_model(&r.input_path, r.input_limit_bytes, &r.river_id)?;
    let encoded = patch(model, &r.areas_json)?;
    crate::artifact_json::write(&r.output_path, &encoded)?;
    Ok(
        json!({"schema_version":98,"river_id":r.river_id,"output_path":r.output_path,"bytes":encoded.len()}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ViewRequest {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    input_limit_bytes: u64,
}
fn main_path(model: &Node) -> Result<Vec<String>, String> {
    model
        .get("main_path")
        .ok_or("missing area main path")?
        .array()?
        .iter()
        .map(|n| {
            let text = n.encode();
            let digits = text.strip_prefix('-').unwrap_or(&text);
            if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                return Err("area main path requires integer node IDs".to_owned());
            }
            Ok(text)
        })
        .collect::<Result<Vec<_>, _>>()
}
pub fn run_view() -> Result<Value, String> {
    let r: ViewRequest = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 99 {
        return Err("area file view requires schema 99".into());
    }
    let (model, hash) = read_model(&r.input_path, r.input_limit_bytes, &r.river_id)?;
    let path = main_path(&model)?;
    let mut points = Vec::new();
    if let Some(branches) = model.get("branches") {
        for branch in branches.array()? {
            if !matches!(branch, Node::Object(_)) {
                return Err("area branch must be an object".into());
            }
            let coordinate = |key| -> Result<Value, String> {
                serde_json::from_str(
                    &branch
                        .get(key)
                        .map(Node::encode)
                        .unwrap_or_else(|| "null".into()),
                )
                .map_err(|e| e.to_string())
            };
            points.push([coordinate("junction_lon")?, coordinate("junction_lat")?]);
        }
    }
    Ok(
        json!({"schema_version":99,"river_id":r.river_id,"input_sha256":hash,"main_path":path,"branch_coordinates":points}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct UpdateRequest {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    output_path: std::path::PathBuf,
    input_limit_bytes: u64,
    input_sha256: String,
    areas_json: String,
}
pub fn run_update() -> Result<Value, String> {
    let r: UpdateRequest = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 100 || r.input_path == r.output_path {
        return Err("area file update requires schema 100 and separate paths".into());
    }
    let (model, hash) = read_model(&r.input_path, r.input_limit_bytes, &r.river_id)?;
    if r.input_sha256 != hash {
        return Err("area file changed after view".into());
    }
    let encoded = patch(model, &r.areas_json)?;
    crate::artifact_json::write(&r.output_path, &encoded)?;
    Ok(
        json!({"schema_version":100,"river_id":r.river_id,"output_path":r.output_path,"bytes":encoded.len(),"sha256":format!("{:x}",Sha256::digest(encoded.as_bytes()))}),
    )
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct EnrichRequest {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    output_path: std::path::PathBuf,
    input_limit_bytes: u64,
    input_sha256: String,
    main_coordinates: Vec<[f64; 2]>,
}

/// Query the held GEOS context and publish ordered metadata without a Python roundtrip.
pub(crate) fn enrich(value: Value, index: &crate::areas::Index) -> Result<Value, String> {
    let r: EnrichRequest = serde_json::from_value(value).map_err(|e| e.to_string())?;
    if r.schema_version != 105 || r.input_path == r.output_path {
        return Err("area file enrichment requires schema 105 and separate paths".into());
    }
    let (model, hash) = read_model(&r.input_path, r.input_limit_bytes, &r.river_id)?;
    if r.input_sha256 != hash {
        return Err("area file changed after view".into());
    }
    enrich_model(
        model,
        r.main_coordinates,
        index,
        &r.river_id,
        &r.output_path,
        r.input_limit_bytes,
        105,
    )
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DatasetEnrichRequest {
    schema_version: u32,
    river_id: String,
    input_path: std::path::PathBuf,
    output_path: std::path::PathBuf,
    input_limit_bytes: u64,
}

/// Read one model snapshot and resolve its path against the held regional source.
pub(crate) fn enrich_dataset(
    value: Value,
    index: &crate::areas::Index,
    dataset: &crate::pbf::Imported,
) -> Result<Value, String> {
    let r: DatasetEnrichRequest = serde_json::from_value(value).map_err(|e| e.to_string())?;
    if r.schema_version != 106 || r.input_path == r.output_path {
        return Err("dataset area file enrichment requires schema 106 and separate paths".into());
    }
    let (model, _) = read_model(&r.input_path, r.input_limit_bytes, &r.river_id)?;
    let mut coordinates = Vec::new();
    let mut missing = false;
    for identity in main_path(&model)? {
        match identity
            .parse::<i64>()
            .ok()
            .and_then(|id| dataset.nodes.get(&id))
        {
            Some(node) => coordinates.push([node.lon, node.lat]),
            None => missing = true,
        }
    }
    if missing {
        coordinates.clear();
    }
    enrich_model(
        model,
        coordinates,
        index,
        &r.river_id,
        &r.output_path,
        r.input_limit_bytes,
        106,
    )
}

fn enrich_model(
    model: Node,
    main_coordinates: Vec<[f64; 2]>,
    index: &crate::areas::Index,
    river_id: &str,
    output_path: &std::path::Path,
    limit: u64,
    schema: u32,
) -> Result<Value, String> {
    let mut queries =
        vec![json!({"schema_version":102,"mode":"intersect","coordinates":main_coordinates})];
    if let Some(branches) = model.get("branches") {
        for branch in branches.array()? {
            if !matches!(branch, Node::Object(_)) {
                return Err("area branch must be an object".into());
            }
            let coordinate = |key| -> Result<Option<f64>, String> {
                let text = branch
                    .get(key)
                    .map(Node::encode)
                    .unwrap_or_else(|| "null".into());
                let number: Option<f64> = serde_json::from_str(&text).map_err(|e| e.to_string())?;
                if number.is_some_and(|v| !v.is_finite()) {
                    return Err("invalid area file branch coordinates".into());
                }
                Ok(number)
            };
            let coordinates = match (coordinate("junction_lon")?, coordinate("junction_lat")?) {
                (Some(lon), Some(lat)) => vec![[lon, lat]],
                _ => Vec::new(),
            };
            queries.push(json!({"schema_version":102,"mode":"point","coordinates":coordinates}));
        }
    }
    let mut results = Vec::with_capacity(queries.len());
    for group in queries.chunks(1024) {
        let batch = index.query_batch(json!({"schema_version":104,"queries":group}))?;
        for result in batch.as_array().ok_or("invalid internal area batch")? {
            let mut records = Vec::new();
            for record in result["areas"]
                .as_array()
                .ok_or("invalid internal area result")?
            {
                // This is Python's public insertion order, including match last.
                let mut fields = Vec::new();
                for key in [
                    "object_type",
                    "osm_id",
                    "category",
                    "name",
                    "wikidata_id",
                    "admin_level",
                    "boundary",
                    "match",
                ] {
                    if let Some(value) = record.get(key) {
                        let text = serde_json::to_string(value).map_err(|e| e.to_string())?;
                        let raw = serde_json::from_str(&text).map_err(|e| e.to_string())?;
                        fields.push((key.to_owned(), Node::parse(raw)?));
                    }
                }
                records.push(Node::Object(fields));
            }
            results.push(Node::Array(records));
        }
    }
    let traversed = results.remove(0);
    let encoded = patch_areas(model, traversed, results)?;
    if encoded.len() as u64 > limit {
        return Err("area file output byte limit exceeded".into());
    }
    crate::artifact_json::write(output_path, &encoded)?;
    Ok(
        json!({"schema_version":schema,"river_id":river_id,"output_path":output_path,"bytes":encoded.len(),"sha256":format!("{:x}",Sha256::digest(encoded.as_bytes()))}),
    )
}
