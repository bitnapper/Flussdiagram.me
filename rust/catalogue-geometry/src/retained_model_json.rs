//! Ordered public model serialization from a retained native model.
use crate::artifact_json::{encode, named_raw};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Model,
    Event,
    Branch,
    Passage,
    Receiver,
    SourceBranch,
    Source,
}
impl Kind {
    fn fields(self) -> (&'static [&'static str], usize) {
        match self {
            Self::Model => (
                &[
                    "wikidata_id",
                    "name",
                    "mouth_node_id",
                    "source_node_id",
                    "main_length_km",
                    "main_path",
                    "events",
                    "branches",
                    "mouth_receiver",
                    "source_waterbody",
                    "source_donor",
                    "source_kind",
                    "source_branches",
                    "passages",
                    "metadata",
                    "source",
                ],
                6,
            ),
            Self::Event => (
                &[
                    "node_id",
                    "km",
                    "kind",
                    "label",
                    "object_type",
                    "osm_id",
                    "match_method",
                    "matched_node_ids",
                    "matched_km_range",
                    "boundary_object_type",
                    "boundary_osm_id",
                    "side_distance_km",
                    "side_route_index",
                ],
                4,
            ),
            Self::Branch => (
                &[
                    "way_id",
                    "kind",
                    "label",
                    "junction_node_id",
                    "junction_km",
                    "side",
                    "rejoin_node_id",
                    "rejoin_km",
                    "waterway_type",
                    "ref",
                    "way_ids",
                    "relation_id",
                    "wikidata_id",
                    "river_id",
                    "path_node_ids",
                    "path_length_km",
                    "connections",
                    "name_source",
                    "qa_flags",
                    "underground",
                    "side_distance_km",
                    "side_route_index",
                    "side_tributaries",
                    "side_events",
                    "side_paths",
                    "underground_sections",
                    "junction_lon",
                    "junction_lat",
                    "junction_areas",
                    "transfer_role",
                    "transfer_connections",
                ],
                5,
            ),
            Self::Passage => (
                &[
                    "object_type",
                    "osm_id",
                    "kind",
                    "label",
                    "downstream_node_id",
                    "upstream_node_id",
                    "downstream_km",
                    "upstream_km",
                    "match_method",
                    "matched_node_ids",
                ],
                8,
            ),
            Self::Receiver => (
                &[
                    "object_type",
                    "osm_id",
                    "name",
                    "kind",
                    "bank",
                    "wikidata_id",
                    "flow_direction",
                    "connection_kind",
                    "river_id",
                ],
                4,
            ),
            Self::SourceBranch => (
                &[
                    "name",
                    "way_id",
                    "way_ids",
                    "relation_id",
                    "wikidata_id",
                    "destination",
                    "waterway_type",
                    "side",
                ],
                2,
            ),
            Self::Source => (
                &[
                    "kind",
                    "object_type",
                    "osm_id",
                    "name",
                    "subtype",
                    "wikidata_id",
                ],
                3,
            ),
        }
    }
}
fn default(kind: Kind, key: &str) -> Value {
    match (kind, key) {
        (Kind::Model, "source_kind") => json!("point"),
        (Kind::Event, "object_type") => json!("node"),
        (Kind::Passage, "match_method") => json!("shared_main_nodes"),
        (Kind::Branch, "underground") => json!(false),
        (
            _,
            "events"
            | "branches"
            | "source_branches"
            | "passages"
            | "matched_node_ids"
            | "matched_km_range"
            | "way_ids"
            | "path_node_ids"
            | "connections"
            | "qa_flags"
            | "side_tributaries"
            | "side_events"
            | "side_paths"
            | "underground_sections"
            | "junction_areas"
            | "transfer_connections",
        ) => json!([]),
        _ => Value::Null,
    }
}
fn array(
    value: &Value,
    mut item: impl FnMut(&Value) -> Result<String, String>,
) -> Result<String, String> {
    Ok(format!(
        "[{}]",
        value
            .as_array()
            .ok_or("invalid retained model JSON array")?
            .iter()
            .map(&mut item)
            .collect::<Result<Vec<_>, _>>()?
            .join(",")
    ))
}
pub(crate) fn ordered_map(value: &Value, keys: &[&str]) -> Result<String, String> {
    let map = value
        .as_object()
        .ok_or("invalid retained model JSON mapping")?;
    let mut fields = keys
        .iter()
        .filter_map(|key| map.get(*key).map(|v| (*key, encode(v))))
        .collect::<Vec<_>>();
    fields.extend(
        map.iter()
            .filter(|(key, _)| !keys.contains(&key.as_str()))
            .map(|(k, v)| (k.as_str(), encode(v))),
    );
    Ok(named_raw(fields))
}
fn record(kind: Kind, value: &Value, river_id: &str, metadata: &str) -> Result<String, String> {
    let map = value
        .as_object()
        .ok_or("invalid retained model JSON record")?;
    let (keys, required) = kind.fields();
    if map
        .keys()
        .any(|k| !keys.contains(&k.as_str()) && !(kind == Kind::Model && k == "river_id"))
    {
        return Err("unknown retained model JSON field".into());
    }
    let mut fields = Vec::new();
    for (index, key) in keys.iter().enumerate() {
        if kind == Kind::Model && *key == "metadata" {
            fields.push((*key, metadata.to_owned()));
            continue;
        }
        if kind == Kind::Model && *key == "wikidata_id" {
            fields.push((
                *key,
                encode(&if river_id.starts_with(['R', 'W']) {
                    Value::Null
                } else {
                    json!(river_id)
                }),
            ));
            continue;
        }
        let fallback = default(kind, key);
        let value = map
            .get(*key)
            .or_else(|| (index >= required).then_some(&fallback))
            .ok_or_else(|| format!("missing retained model JSON field {key}"))?;
        let child = match (kind, *key) {
            (Kind::Model, "events") | (Kind::Branch, "side_events") => Some(Kind::Event),
            (Kind::Model, "branches") | (Kind::Branch, "side_tributaries") => Some(Kind::Branch),
            (Kind::Model, "passages") => Some(Kind::Passage),
            (Kind::Model, "source_branches") => Some(Kind::SourceBranch),
            _ => None,
        };
        let content = if let Some(child) = child {
            array(value, |v| record(child, v, river_id, metadata))?
        } else if kind == Kind::Model
            && [
                "mouth_receiver",
                "source_waterbody",
                "source_donor",
                "source",
            ]
            .contains(key)
        {
            if value.is_null() {
                "null".into()
            } else {
                record(
                    if *key == "source" {
                        Kind::Source
                    } else {
                        Kind::Receiver
                    },
                    value,
                    river_id,
                    metadata,
                )?
            }
        } else if kind == Kind::Branch
            && ["connections", "transfer_connections", "side_paths"].contains(key)
        {
            let order: &[&str] = match *key {
                "connections" => &["node_id", "km", "role"],
                "transfer_connections" => &[
                    "node_id",
                    "object_type",
                    "osm_id",
                    "name",
                    "wikidata_id",
                    "waterway_type",
                    "role",
                ],
                _ => &[
                    "node_ids",
                    "way_ids",
                    "start_node_id",
                    "end_node_id",
                    "start_distance_km",
                    "end_distance_km",
                ],
            };
            array(value, |v| ordered_map(v, order))?
        } else {
            encode(value)
        };
        fields.push((*key, content));
    }
    if kind == Kind::Model && river_id.starts_with(['R', 'W']) {
        fields.push(("river_id", encode(&json!(river_id))));
    }
    Ok(named_raw(fields))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    metadata_json: String,
    output_path: std::path::PathBuf,
}
pub(crate) fn write(model: &Value, river_id: &str, request: Value) -> Result<Value, String> {
    let r: Request = serde_json::from_value(request).map_err(|e| e.to_string())?;
    if r.schema_version != 97 {
        return Err("retained model JSON requires schema 97".into());
    }
    let raw: &serde_json::value::RawValue =
        serde_json::from_str(&r.metadata_json).map_err(|e| e.to_string())?;
    if !raw.get().starts_with('{') {
        return Err("model metadata must be an object".into());
    }
    let mut metadata = String::new();
    crate::artifact_json::encode_raw(raw, &mut metadata)?;
    let content = record(Kind::Model, model, river_id, &metadata)?;
    crate::artifact_json::write(&r.output_path, &content)?;
    Ok(
        json!({"schema_version":97,"river_id":river_id,"output_path":r.output_path,"bytes":content.len()}),
    )
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MetadataFile {
    schema_version: u32,
    key: String,
    river_id: String,
    output_path: std::path::PathBuf,
    bytes: u64,
    sha256: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PreparedRequest {
    schema_version: u32,
    metadata_file: MetadataFile,
    metadata_limit_bytes: u64,
    output_path: std::path::PathBuf,
}

pub(crate) fn write_prepared(
    model: &Value,
    key: &str,
    river_id: &str,
    request: Value,
) -> Result<Value, String> {
    use sha2::{Digest, Sha256};
    use std::io::Read;
    let r: PreparedRequest = serde_json::from_value(request).map_err(|e| e.to_string())?;
    let file = &r.metadata_file;
    if r.schema_version != 126
        || file.schema_version != 123
        || file.key != key
        || file.river_id != river_id
        || file.bytes == 0
        || file.bytes > r.metadata_limit_bytes
        || r.metadata_limit_bytes == u64::MAX
        || file.sha256.len() != 64
        || !file
            .sha256
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Err("invalid prepared model metadata file binding".into());
    }
    let mut bytes = Vec::new();
    std::fs::File::open(&file.output_path)
        .map_err(|e| e.to_string())?
        .take(file.bytes + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() as u64 != file.bytes || format!("{:x}", Sha256::digest(&bytes)) != file.sha256 {
        return Err("prepared model metadata file changed".into());
    }
    let raw: &serde_json::value::RawValue =
        serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    if !raw.get().starts_with('{') {
        return Err("prepared model metadata must be an object".into());
    }
    let mut metadata = String::new();
    crate::artifact_json::encode_raw(raw, &mut metadata)?;
    if metadata.as_bytes() != bytes {
        return Err("prepared model metadata must be canonical".into());
    }
    let content = record(Kind::Model, model, river_id, &metadata)?;
    crate::artifact_json::write(&r.output_path, &content)?;
    Ok(
        json!({"schema_version":126,"key":key,"river_id":river_id,"output_path":r.output_path,
        "bytes":content.len(),"sha256":format!("{:x}", Sha256::digest(content.as_bytes()))}),
    )
}
