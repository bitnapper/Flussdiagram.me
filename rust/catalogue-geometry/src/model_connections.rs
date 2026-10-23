//! Directed endpoints and proven terminal-parent assignments from held state.
use crate::{pbf, raw};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct WayIdentity {
    way_id: i64,
    river_id: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    way_river_ids: Vec<WayIdentity>,
}
fn receiver(mut value: Value) -> Result<Value, String> {
    if value.is_null() {
        return Ok(value);
    }
    if !value.is_object() {
        return Err("invalid native receiver".into());
    }
    value
        .as_object_mut()
        .unwrap()
        .remove("metadata_relation_id");
    for field in ["bank", "flow_direction", "connection_kind", "river_id"] {
        if value.get(field).is_none() {
            value[field] = Value::Null;
        }
    }
    Ok(value)
}
pub(super) fn build(
    data: &pbf::Imported,
    state: &Value,
    config: Configuration,
) -> Result<Value, String> {
    if config.schema_version != 77 || state["schema_version"] != 1 || !state.is_object() {
        return Err("model connections requires schema_version 77 and native model state".into());
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let path: Vec<i64> = serde_json::from_value(state["positions"]["path_node_ids"].clone())
        .map_err(|e| e.to_string())?;
    if path.is_empty() || path.iter().any(|id| !data.nodes.contains_key(id)) {
        return Err("invalid retained connection path".into());
    }
    let mut index: BTreeMap<i64, Vec<i64>> = BTreeMap::new();
    for id in &order.relations {
        let relation = &data.relations[id];
        if raw::tag(&relation.tags, "type") != "waterway" && !relation.tags.contains_key("waterway")
        {
            continue;
        }
        let mut seen = std::collections::HashSet::new();
        for way in relation
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
        {
            if seen.insert(way) {
                index.entry(way).or_default().push(*id);
            }
        }
    }
    let relation_index: Vec<_> = index
        .into_iter()
        .map(|(way_id, relation_ids)| json!({"way_id":way_id,"relation_ids":relation_ids}))
        .collect();
    let select = |mode: &str| -> Result<Value, String> {
        let result = crate::endpoint_connections::retained(
            data,
            json!({"mode":mode,"path":path,
            "main_way_ids":state["graph"]["main_way_ids"],
            "relation_index":relation_index,"way_river_ids":if mode=="mouth" {json!([])}else{json!(config.way_river_ids)}}),
        )?;
        receiver(result["receiver"].clone())
    };
    let context = &state["terminal_context"];
    let assign = |mode: &str| -> Result<Value, String> {
        let id = context["relation_id"]
            .as_i64()
            .ok_or("invalid parent relation ID")?;
        let parent = data.relations.get(&id).ok_or("missing parent relation")?;
        let ids: Vec<i64> = serde_json::from_value(
            context
                .get("all_parent_way_ids")
                .unwrap_or(&context["way_ids"])
                .clone(),
        )
        .map_err(|e| e.to_string())?;
        let result = crate::terminal_context::retained(
            data,
            json!({"mode":mode,"path":path,
            "route":if mode=="source" {context["route"].clone()}else{json!([])},"parent":{"id":id,"tags":parent.tags},
            "parent_way_ids":ids}),
        )?;
        receiver(result["receiver"].clone())
    };
    let mouth = if !context.is_null() {
        assign("mouth")?
    } else if !state["mouth_waterbody"].is_null() {
        receiver(state["mouth_waterbody"].clone())?
    } else {
        select("mouth")?
    };
    // Branch formation/diversion decisions will determine whether these source
    // candidates are adopted. Do not publish a final source_donor prematurely.
    let continuation = select("source")?;
    let terminal_donor = if !context.is_null() && state["source_waterbody"].is_null() {
        assign("source")?
    } else {
        Value::Null
    };
    Ok(crate::worker_protocol::model_fields([
        ("mouth_receiver", mouth),
        ("source_continuation_candidate", continuation),
        ("terminal_source_donor", terminal_donor),
    ]))
}
