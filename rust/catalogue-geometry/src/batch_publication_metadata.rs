//! Ordered publication metadata from the live native source and completed QA.
use crate::{
    artifact_json::{encode, named_raw},
    pbf,
    retained_model_json::ordered_map,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::Write;
use std::path::Path;

const BASE: &[&str] = &[
    "main_way_count",
    "terminal_parent_connection",
    "terminal_connection_diagnostics",
    "underground_main_sections",
    "node_count",
    "edge_count",
    "suppressed_mouth_way_ids",
    "unresolved_side_stream_components",
    "source_waterbody_candidates",
    "source_formation_candidates",
    "source_formation_rejected_reason",
    "incomplete_side_stream_paths",
    "mouth_way_id",
];

fn nested_order(key: &str) -> &'static [&'static str] {
    match key {
        "terminal_parent_connection" => &["relation_id", "source_node_id", "mouth_node_id"],
        "terminal_connection_diagnostics" => &["reason", "relation_id", "relation_ids", "node_ids"],
        "unresolved_side_stream_components" => &[
            "outlet_node_id",
            "inlet_node_id",
            "node_count",
            "node_ids",
            "way_ids",
            "reason",
            "limit",
        ],
        "source_waterbody_candidates" => &["object_type", "osm_id", "name", "kind"],
        "source_formation_candidates" => &[
            "name",
            "way_ids",
            "relation_id",
            "wikidata_id",
            "destination",
        ],
        "incomplete_side_stream_paths" => &["way_id", "missing_segments", "node_ids"],
        _ => &[],
    }
}
fn base_value(key: &str, value: &Value) -> Result<String, String> {
    let order = nested_order(key);
    if order.is_empty() || value.is_null() {
        return Ok(encode(value));
    }
    if key == "terminal_parent_connection" {
        return ordered_map(value, order);
    }
    let rows = value
        .as_array()
        .ok_or("invalid native metadata diagnostics")?;
    Ok(format!(
        "[{}]",
        rows.iter()
            .map(|v| ordered_map(v, order))
            .collect::<Result<Vec<_>, _>>()?
            .join(",")
    ))
}

fn objects(
    data: &pbf::Imported,
    graph: &Value,
    model: &Value,
    river_id: &str,
) -> Result<String, String> {
    let relations: Vec<_> = data
        .relations
        .values()
        .map(|r| json!({"osm_id":r.id,"wikidata_id":r.tags.get("wikidata")}))
        .collect();
    let plan = crate::osm_metadata::build_retained_plan(
        json!({"relations":relations}),
        graph,
        model,
        river_id,
    )?;
    let orders = data
        .tag_orders
        .as_ref()
        .ok_or("native metadata requires original tag order")?;
    let mut rows = Vec::new();
    for object in plan["objects"]
        .as_array()
        .ok_or("invalid native metadata plan")?
    {
        let id = object["osm_id"]
            .as_i64()
            .ok_or("invalid native metadata identity")?;
        let kind = object["object_type"]
            .as_str()
            .ok_or("invalid native metadata type")?;
        let (tags, keys) = match kind {
            "node" if data.nodes.contains_key(&id) => (
                data.node_tags.get(&id).cloned().unwrap_or_default(),
                orders.nodes.get(&id),
            ),
            "way" if data.ways.contains_key(&id) => {
                (data.ways[&id].tags.clone(), orders.ways.get(&id))
            }
            "relation" if data.relations.contains_key(&id) => {
                (data.relations[&id].tags.clone(), orders.relations.get(&id))
            }
            "node" | "way" | "relation" => continue,
            _ => return Err("invalid native metadata type".into()),
        };
        let keys: Vec<_> = keys
            .map(|v| v.iter().collect())
            .unwrap_or_else(|| tags.keys().collect());
        if keys.len() != tags.len()
            || keys.iter().collect::<std::collections::HashSet<_>>().len() != keys.len()
            || keys.iter().any(|k| !tags.contains_key(*k))
        {
            return Err("invalid native metadata tag order".into());
        }
        let tags = named_raw(
            keys.into_iter()
                .map(|k| (k.as_str(), encode(&json!(tags[k])))),
        );
        rows.push(named_raw([
            ("object_type", encode(&object["object_type"])),
            ("osm_id", encode(&object["osm_id"])),
            ("roles", encode(&object["roles"])),
            ("tags", tags),
        ]));
    }
    Ok(format!("[{}]", rows.join(",")))
}

fn findings(qa: &Value, metadata: &Value, river_id: &str) -> Result<String, String> {
    if qa["schema_version"] != 1 {
        return Err("invalid prepared metadata QA schema".into());
    }
    fn diagnostics(
        metadata: &Value,
        field: &str,
        terminal: bool,
    ) -> Result<Vec<(Value, String)>, String> {
        let mut out = Vec::new();
        for raw in metadata[field].as_array().cloned().unwrap_or_default() {
            let map = raw.as_object().ok_or("invalid native diagnostic record")?;
            let order = nested_order(field);
            let mut keys: Vec<&str> = order
                .iter()
                .copied()
                .filter(|k| map.contains_key(*k))
                .chain(
                    map.keys()
                        .map(String::as_str)
                        .filter(|k| !order.contains(k)),
                )
                .collect();
            let mut normalized = raw.clone();
            if terminal
                && raw
                    .get("relation_ids")
                    .is_none_or(|v| v.is_null() || v.as_array().is_some_and(Vec::is_empty))
            {
                normalized["relation_ids"] = json!([raw["relation_id"].clone()]);
                if !map.contains_key("relation_ids") {
                    keys.push("relation_ids");
                }
            }
            let text = named_raw(keys.into_iter().map(|k| (k, encode(&normalized[k]))));
            out.push((normalized, text));
        }
        Ok(out)
    }
    let mut incomplete = diagnostics(metadata, "incomplete_side_stream_paths", false)?;
    let mut terminal = diagnostics(metadata, "terminal_connection_diagnostics", true)?;
    let mut rows = Vec::new();
    for finding in qa["findings"]
        .as_array()
        .ok_or("invalid prepared metadata findings")?
    {
        if finding["wikidata_id"] != river_id {
            return Err("foreign prepared metadata finding".into());
        }
        let code = finding["code"]
            .as_str()
            .ok_or("invalid prepared metadata finding code")?;
        let details = &finding["details"];
        let detail_json = if code == "incomplete_side_stream_path"
            || code == "uncertain_terminal_parent_connection"
        {
            let originals = if code == "incomplete_side_stream_path" {
                &mut incomplete
            } else {
                &mut terminal
            };
            let position = originals
                .iter()
                .position(|(d, _)| d == details)
                .ok_or("invalid native diagnostic provenance")?;
            originals.remove(position).1
        } else if code.starts_with("side_network_") && !details.is_null() {
            let order = [
                "node_ids",
                "way_ids",
                "node_count",
                "limit",
                "canal_id",
                "parent_relation_id",
            ];
            named_raw(
                order
                    .iter()
                    .filter_map(|k| details.get(*k).map(|v| (*k, encode(v)))),
            )
        } else {
            encode(details)
        };
        let mut fields = vec![
            ("code", encode(&finding["code"])),
            ("severity", encode(&finding["severity"])),
            ("message", encode(&finding["message"])),
        ];
        for key in ["wikidata_id", "object_type", "osm_id", "details"] {
            if !finding[key].is_null() {
                fields.push((
                    key,
                    if key == "details" {
                        detail_json.clone()
                    } else {
                        encode(&finding[key])
                    },
                ));
            }
        }
        rows.push(named_raw(fields));
    }
    Ok(format!("[{}]", rows.join(",")))
}

pub(crate) fn write(
    data: &pbf::Imported,
    graph: &Value,
    model: &Value,
    qa: &Value,
    river_id: &str,
    path: &Path,
    limit: u64,
) -> Result<Value, String> {
    let metadata = model["metadata"]
        .as_object()
        .ok_or("missing native model metadata")?;
    let objects = objects(data, graph, model, river_id)?;
    let qa = findings(qa, &model["metadata"], river_id)?;
    let mut fields: Vec<(&str, String)> = Vec::new();
    for key in BASE
        .iter()
        .copied()
        .filter(|k| metadata.contains_key(*k))
        .chain(
            metadata
                .keys()
                .map(String::as_str)
                .filter(|k| !BASE.contains(k)),
        )
    {
        let value = match key {
            "osm_objects" => objects.clone(),
            "qa_findings" => qa.clone(),
            _ => base_value(key, &metadata[key])?,
        };
        fields.push((key, value));
    }
    if !metadata.contains_key("osm_objects") {
        fields.push(("osm_objects", objects));
    }
    if !metadata.contains_key("qa_findings") {
        fields.push(("qa_findings", qa));
    }
    let content = named_raw(fields);
    if content.len() as u64 > limit {
        return Err("native metadata byte limit exceeded".into());
    }
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    if let Err(error) = file
        .write_all(content.as_bytes())
        .and_then(|_| file.flush())
    {
        drop(file);
        let _ = std::fs::remove_file(path);
        return Err(error.to_string());
    }
    Ok(
        json!({"schema_version":123,"river_id":river_id,"output_path":path,"bytes":content.len(),
        "sha256":format!("{:x}", Sha256::digest(content.as_bytes()))}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn terminal_fallback_preserves_original_optional_and_extra_field_order() {
        for relation_ids in [None, Some(Value::Null), Some(json!([])), Some(json!([7]))] {
            let mut raw = json!({"reason":"x","relation_id":7,"node_ids":[1],"extra":0});
            if let Some(value) = relation_ids.clone() {
                raw["relation_ids"] = value;
            }
            let mut details = raw.clone();
            details["relation_ids"] = json!([7]);
            let qa = json!({"schema_version":1,"findings":[{"code":"uncertain_terminal_parent_connection",
                "severity":"warning","message":"x","wikidata_id":"Q1","object_type":null,"osm_id":null,"details":details}]});
            let metadata = json!({"terminal_connection_diagnostics":[raw]});
            let text = findings(&qa, &metadata, "Q1").unwrap();
            let expected = if relation_ids.is_none() {
                r#""details":{"reason":"x","relation_id":7,"node_ids":[1],"extra":0,"relation_ids":[7]}"#
            } else {
                r#""details":{"reason":"x","relation_id":7,"relation_ids":[7],"node_ids":[1],"extra":0}"#
            };
            assert!(text.contains(expected), "{text}");
        }
    }

    #[test]
    fn diagnostics_cannot_be_fabricated_or_consumed_twice() {
        let finding = json!({"code":"incomplete_side_stream_path","severity":"warning","message":"x",
            "wikidata_id":"Q1","object_type":null,"osm_id":null,"details":{"way_id":1,"missing_segments":2,"node_ids":[3]}});
        let metadata = json!({"incomplete_side_stream_paths":[finding["details"].clone()]});
        let mut qa = json!({"schema_version":1,"findings":[finding.clone()]});
        assert!(findings(&qa, &metadata, "Q1").is_ok());
        qa["findings"] = json!([finding.clone(), finding]);
        assert!(findings(&qa, &metadata, "Q1").is_err());
        assert!(findings(&qa, &json!({}), "Q1").is_err());
        assert!(findings(&qa, &metadata, "Q2").is_err());
    }
}
