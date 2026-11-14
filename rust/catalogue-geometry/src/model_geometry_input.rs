//! Dependency-complete packets from retained data, without whole-dataset JSON copies.
use crate::{pbf, raw};
use serde_json::{json, Value};
use std::collections::HashSet;

fn integer(v: &Value) -> Result<i64, String> {
    v.as_i64()
        .ok_or_else(|| "invalid retained geometry ID".into())
}
fn route_nodes(packet: &Value) -> Result<HashSet<i64>, String> {
    let mut ids = HashSet::new();
    if let Some(path) = packet["path"].as_array() {
        for p in path {
            ids.insert(integer(&p["id"])?);
        }
    }
    if let Some(segments) = packet["segments"].as_array() {
        for s in segments {
            for n in s["nodes"]
                .as_array()
                .ok_or("invalid retained geometry segment")?
            {
                ids.insert(integer(n)?);
            }
        }
    }
    Ok(ids)
}
fn nodes(data: &pbf::Imported, ids: &HashSet<i64>) -> Vec<Value> {
    // Consumers only look coordinates up by ID; node packet order is irrelevant.
    // Sorting keeps diagnostics and packets deterministic without scanning all nodes.
    let mut ids: Vec<_> = ids.iter().copied().collect();
    ids.sort_unstable();
    ids.into_iter()
        .filter_map(|id| {
            data.nodes
                .get(&id)
                .map(|n| json!({"id":id,"lon":n.lon,"lat":n.lat}))
        })
        .collect()
}
fn way(data: &pbf::Imported, id: i64) -> Value {
    let w = &data.ways[&id];
    json!({"id":id,"nodes":w.nodes,"tags":w.tags})
}
fn rule_match(tags: &raw::Tags, rules: &[[String; 3]]) -> bool {
    rules.iter().any(|r| tags.get(&r[0]) == Some(&r[1]))
}
fn water(tags: &raw::Tags) -> bool {
    (raw::tag(tags, "natural") == "water" || !raw::tag(tags, "water").is_empty())
        && !matches!(raw::tag(tags, "water"), "river" | "stream")
        && raw::tag(tags, "waterway") != "riverbank"
}
pub(crate) fn passages(
    data: &pbf::Imported,
    path: &[Value],
    relation_ids: &[i64],
    way_ids: &[i64],
    member_ids: &HashSet<i64>,
) -> Result<Value, String> {
    let mut packet = json!({"schema_version":17,"path":path,"member_way_ids":member_ids});
    let mut selected_nodes = route_nodes(&packet)?;
    let mut selected_ways = HashSet::new();
    let mut relations = Vec::new();
    let mut selected_relations = Vec::new();
    for id in relation_ids {
        let r = data
            .relations
            .get(id)
            .ok_or("unknown retained passage relation")?;
        if raw::tag(&r.tags, "type") != "multipolygon" || !water(&r.tags) {
            continue;
        }
        let outer: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way" && m.role.as_deref() != Some("inner"))
            .filter_map(|m| m.r#ref)
            .collect();
        let inner: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way" && m.role.as_deref() == Some("inner"))
            .filter_map(|m| m.r#ref)
            .collect();
        selected_ways.extend(outer.iter().chain(&inner).copied());
        relations.push(json!({"id":id,"tags":r.tags,"outer_way_ids":outer,"inner_way_ids":inner}));
        selected_relations.push(*id);
    }
    let mut candidates = Vec::new();
    for id in way_ids {
        let w = data.ways.get(id).ok_or("unknown retained passage way")?;
        if raw::tag(&w.tags, "waterway") == "rapids"
            || (w.nodes.len() >= 4 && w.nodes.first() == w.nodes.last() && water(&w.tags))
        {
            selected_ways.insert(*id);
            candidates.push(*id);
        }
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ways: Vec<_> = order
        .ways
        .iter()
        .filter(|id| selected_ways.contains(id))
        .map(|id| {
            selected_nodes.extend(data.ways[id].nodes.iter().copied());
            way(data, *id)
        })
        .collect();
    packet["nodes"] = Value::Array(nodes(data, &selected_nodes));
    packet["ways"] = Value::Array(ways);
    packet["relations"] = Value::Array(relations);
    packet["relation_ids"] = json!(selected_relations);
    packet["way_ids"] = json!(candidates);
    Ok(packet)
}

pub(crate) fn structures(data: &pbf::Imported, mut packet: Value) -> Result<Value, String> {
    let way_rules: Vec<[String; 3]> =
        serde_json::from_value(packet["way_rules"].clone()).map_err(|e| e.to_string())?;
    let relation_rules: Vec<[String; 3]> =
        serde_json::from_value(packet["relation_rules"].clone()).map_err(|e| e.to_string())?;
    let mut selected_nodes = route_nodes(&packet)?;
    let mut selected_ways = HashSet::new();
    let mut selected_relations = HashSet::new();
    for p in packet["passages"]
        .as_array()
        .ok_or("missing retained passages")?
    {
        let id = integer(&p["osm_id"])?;
        if p["object_type"] == "relation" {
            selected_relations.insert(id);
        } else if p["object_type"] == "way" {
            selected_ways.insert(id);
        }
        selected_nodes.insert(integer(&p["downstream_node_id"])?);
        selected_nodes.insert(integer(&p["upstream_node_id"])?);
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let mut relations = Vec::new();
    for id in &order.relations {
        let r = &data.relations[id];
        if !selected_relations.contains(id) && !rule_match(&r.tags, &relation_rules) {
            continue;
        }
        let ways: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
            .collect();
        let points: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "node")
            .filter_map(|m| m.r#ref)
            .collect();
        selected_ways.extend(ways.iter().copied());
        selected_nodes.extend(points.iter().copied());
        relations.push(json!({"id":id,"tags":r.tags,"way_ids":ways,"node_ids":points}));
    }
    let mut ways = Vec::new();
    for id in &order.ways {
        let w = &data.ways[id];
        if selected_ways.contains(id) || rule_match(&w.tags, &way_rules) {
            selected_nodes.extend(w.nodes.iter().copied());
            ways.push(way(data, *id));
        }
    }
    packet["nodes"] = Value::Array(nodes(data, &selected_nodes));
    packet["ways"] = Value::Array(ways);
    packet["relations"] = Value::Array(relations);
    Ok(packet)
}

pub(crate) fn crossings(
    data: &pbf::Imported,
    mut packet: Value,
    whitespace: &str,
) -> Result<Value, String> {
    let mut selected_nodes = route_nodes(&packet)?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let mut ways = Vec::new();
    for id in &order.ways {
        let w = &data.ways[id];
        let bridge = raw::tag(&w.tags, "bridge");
        if bridge.is_empty() || bridge == "no" {
            continue;
        }
        let tunnel = raw::tag(&w.tags, "tunnel");
        let normalized = if tunnel
            .trim_matches(|ch| whitespace.contains(ch))
            .eq_ignore_ascii_case("culvert")
        {
            "culvert"
        } else {
            ""
        };
        selected_nodes.extend(w.nodes.iter().copied());
        let mut item = way(data, *id);
        item["tunnel_normalized"] = json!(normalized);
        ways.push(item);
    }
    packet["nodes"] = Value::Array(nodes(data, &selected_nodes));
    packet["ways"] = Value::Array(ways);
    Ok(packet)
}
