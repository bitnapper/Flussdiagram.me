//! Directed transfer composition; imported data and intermediate graphs stay native.
use crate::{id_order::IdSet, pbf, raw, worker_protocol::execute};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::HashSet;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    ordering: String,
    sum_mode: String,
}
fn ids(value: &Value) -> Result<Vec<i64>, String> {
    value
        .as_array()
        .ok_or("missing transfer ID list")?
        .iter()
        .map(|v| v.as_i64().ok_or_else(|| "invalid transfer ID".into()))
        .collect()
}
pub(super) fn build(
    data: &pbf::Imported,
    state: &Value,
    config: Configuration,
) -> Result<Value, String> {
    if config.schema_version != 78
        || config.ordering != "cpython_64_networkx_filtered_v1"
        || !matches!(config.sum_mode.as_str(), "plain" | "compensated")
        || state["schema_version"] != 1
        || !state.is_object()
    {
        return Err("model transfers requires schema_version 78 and native model state".into());
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let path = ids(&state["positions"]["path_node_ids"])?;
    let distances = state["positions"]["distances_m"]
        .as_array()
        .ok_or("missing native distances")?;
    if path.is_empty()
        || path.len() != distances.len()
        || path.iter().any(|id| !data.nodes.contains_key(id))
        || distances
            .iter()
            .any(|d| !d.as_f64().is_some_and(f64::is_finite))
    {
        return Err("invalid retained transfer path".into());
    }
    let main_ids = ids(&state["graph"]["main_way_ids"])?;
    let main: HashSet<_> = main_ids.iter().copied().collect();
    let identity = state["river_id"]
        .as_str()
        .ok_or("missing native river identity")?;
    let mut name = identity.to_string();
    for id in &order.relations {
        let rel = &data.relations[id];
        if raw::tag(&rel.tags, "wikidata") == identity || format!("R{id}") == identity {
            name = rel
                .tags
                .get("name")
                .cloned()
                .unwrap_or_else(|| name.clone());
            break;
        }
    }
    if name == identity {
        // Graph main IDs have sorted serialization; the legacy name fallback
        // observes the CPython set built by graph selection.
        let parts = &state["graph"]["main_way_parts"];
        let main_order = if parts.is_null() {
            IdSet::from_iter(main_ids.iter().copied())
        } else {
            let direct = IdSet::from_iter(ids(&parts["direct"])?);
            let excluded: HashSet<_> = ids(&parts["excluded"])?.into_iter().collect();
            let included = IdSet::from_iter(ids(&parts["included"])?);
            direct.difference(&excluded).union(&included)
        };
        for id in main_order.iter() {
            if let Some(label) = data
                .ways
                .get(&id)
                .and_then(|w| w.tags.get("name"))
                .filter(|s| !s.is_empty())
            {
                name = label.clone();
                break;
            }
        }
    }
    let nodes: Vec<_> = order
        .nodes
        .iter()
        .map(|id| {
            let n = &data.nodes[id];
            json!({"id":id,"lon":n.lon,"lat":n.lat})
        })
        .collect();
    let ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| {
            let w = &data.ways[id];
            json!({"id":id,"nodes":w.nodes,"tags":w.tags})
        })
        .collect();
    let relations: Vec<_> = order
        .relations
        .iter()
        .map(|id| {
            let r = &data.relations[id];
            json!({"id":id,"tags":r.tags,"members":r.members.iter().map(|m|
            json!({"object_type":m.kind,"reference":m.r#ref,"valid":true})).collect::<Vec<_>>()})
        })
        .collect();
    let iteration: Vec<_> = order
        .relations
        .iter()
        .filter_map(|id| {
            let rel = &data.relations[id];
            if raw::tag(&rel.tags, "type") != "waterway" && !rel.tags.contains_key("waterway") {
                return None;
            }
            let members = IdSet::from_iter(
                rel.members
                    .iter()
                    .filter(|m| m.kind == "way")
                    .filter_map(|m| m.r#ref)
                    .filter(|id| data.ways.contains_key(id)),
            );
            Some(json!({"relation_id":id,"way_ids":members.difference_order(&main)}))
        })
        .collect();
    let mut request = json!({"schema_version":34,"mode":"prepare","path":path,"main_way_ids":main_ids,
        "distances":path.iter().zip(distances).map(|(node,distance_m)| json!({"node":node,"distance_m":distance_m})).collect::<Vec<_>>(),
        "river_name":name,"nodes":nodes,"ways":ways,"relations":relations,"way_iteration":iteration,
        "geodesic_runtime":state["geodesic_runtime"],"sum_mode":config.sum_mode,"graphs":[],"views":[]});
    let prepared = execute("--transfers", request.clone())?;
    let frames = prepared["graphs"]
        .as_array()
        .ok_or("missing native transfer frames")?;
    let mut views = Vec::new();
    for frame in frames {
        let node_order = ids(&frame["node_order"])?;
        let mut components = Vec::new();
        for members in frame["components"]
            .as_array()
            .ok_or("missing native transfer components")?
        {
            let members = IdSet::from_iter(ids(members)?);
            let allowed: HashSet<_> = members.iter().collect();
            let subgraph_nodes = IdSet::from_iter(members.iter());
            let view: Vec<_> = if allowed.len() * 2 < node_order.len() {
                subgraph_nodes.iter().collect()
            } else {
                node_order
                    .iter()
                    .filter(|n| allowed.contains(n))
                    .copied()
                    .collect()
            };
            components.push(view);
        }
        views.push(json!({"relation_id":frame["relation_id"],"components":components}));
    }
    request["graphs"] = prepared["graphs"].clone();
    request["views"] = json!(views);
    request["mode"] = json!("finish");
    let mut result = execute("--transfers", request)?;
    Ok(crate::worker_protocol::model_fields([
        ("transfer_branches", result["branches"].take()),
        ("transfer_way_ids", result["consumed_way_ids"].take()),
        ("river_name", Value::String(name)),
    ]))
}
