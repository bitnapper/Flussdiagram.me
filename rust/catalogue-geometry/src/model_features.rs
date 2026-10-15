//! Passage and projected-event composition from retained native model state.
use crate::{pbf, raw, worker_protocol::execute};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    geos_library: String,
    geos_version: String,
    feature_specs: Value,
    network_feature_specs: Value,
    way_rules: Value,
    relation_rules: Value,
    whitespace: String,
}
fn array(v: &Value) -> Result<&Vec<Value>, String> {
    v.as_array()
        .ok_or_else(|| "invalid model state list".into())
}
fn integer(v: &Value) -> Result<i64, String> {
    v.as_i64().ok_or_else(|| "invalid model state ID".into())
}
fn number(v: &Value) -> Result<f64, String> {
    v.as_f64()
        .filter(|n| n.is_finite())
        .ok_or_else(|| "invalid model state number".into())
}
fn event(raw: &Value, node: Value, object_type: &str, osm: Value, method: Value) -> Value {
    let mut value = json!({"node_id":node,"km":raw["km"],"kind":raw["kind"],"label":raw["label"],
        "object_type":object_type,"osm_id":osm,"match_method":method,
        "matched_node_ids":[],"matched_km_range":[],"boundary_object_type":null,"boundary_osm_id":null,
        "side_distance_km":null,"side_route_index":null});
    for key in [
        "matched_node_ids",
        "matched_km_range",
        "boundary_object_type",
        "boundary_osm_id",
    ] {
        if let Some(v) = raw.get(key) {
            value[key] = v.clone();
        }
    }
    value
}
pub(super) fn build(
    data: &pbf::Imported,
    mut state: Value,
    config: Configuration,
) -> Result<Value, String> {
    if config.schema_version != 76 || state["schema_version"] != 1 || !state.is_object() {
        return Err("model features requires schema_version 76 and a native model state".into());
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ids: Vec<_> = array(&state["positions"]["path_node_ids"])?
        .iter()
        .map(integer)
        .collect::<Result<_, _>>()?;
    let distances = array(&state["positions"]["distances_m"])?;
    if ids.is_empty()
        || ids.len() != distances.len()
        || ids.iter().any(|id| !data.nodes.contains_key(id))
    {
        return Err("invalid retained model path".into());
    }
    for d in distances {
        number(d)?;
    }
    let path: Vec<_> = ids
        .iter()
        .zip(distances)
        .map(|(id, distance)| json!({"id":id,"distance_m":distance}))
        .collect();
    let main_ids = &state["graph"]["main_way_ids"];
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
    let relations:Vec<_>=order.relations.iter().map(|id|{let r=&data.relations[id];json!({"id":id,"tags":r.tags,
        "outer_way_ids":r.members.iter().filter(|m|m.kind=="way" && m.role.as_deref()!=Some("inner")).filter_map(|m|m.r#ref).collect::<Vec<_>>(),
        "inner_way_ids":r.members.iter().filter(|m|m.kind=="way" && m.role.as_deref()==Some("inner")).filter_map(|m|m.r#ref).collect::<Vec<_>>()})}).collect();
    let plans = execute(
        "--passage-nodes",
        json!({"schema_version":17,"nodes":nodes,"ways":ways,"relations":relations,
        "path":path,"relation_ids":order.relations,"way_ids":order.ways,"member_way_ids":[]}),
    )?;
    let plain_ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| json!({"id":id,"nodes":data.ways[id].nodes}))
        .collect();
    let mut passages = Vec::new();
    for plan in array(&plans["plans"])? {
        let mut passage = plan["passage"].clone();
        if plan["needs_polygon"] == true {
            let id = integer(&plan["osm_id"])?;
            let target = if plan["object_type"] == "way" {
                let way = data.ways.get(&id).ok_or("unknown passage way")?;
                json!({"object_type":"way","osm_id":id,"tags":way.tags,"node_ids":way.nodes,"members":[]})
            } else {
                let relation = data.relations.get(&id).ok_or("unknown passage relation")?;
                json!({"object_type":"relation","osm_id":id,"tags":relation.tags,"node_ids":[],
                    "members":relation.members.iter().map(|m|json!({"object_type":m.kind,"reference":m.r#ref,"role":m.role})).collect::<Vec<_>>()})
            };
            let result = execute(
                "--polygon-passages",
                json!({"schema_version":18,"geos_library":config.geos_library,
                "geos_version":config.geos_version,"nodes":nodes,"ways":plain_ways,"path":path,"target":target}),
            )?;
            passage = result["passage"].clone();
        }
        if passage.is_null() {
            continue;
        }
        let source = &state["source_waterbody"];
        if !source.is_null()
            && passage["object_type"] == source["object_type"]
            && passage["osm_id"] == source["osm_id"]
        {
            continue;
        }
        number(&passage["downstream_km"])?;
        number(&passage["upstream_km"])?;
        passages.push(passage);
    }
    passages.sort_by(|a, b| {
        a["downstream_km"]
            .as_f64()
            .unwrap()
            .partial_cmp(&b["downstream_km"].as_f64().unwrap())
            .unwrap()
            .then_with(|| {
                b["upstream_km"]
                    .as_f64()
                    .unwrap()
                    .partial_cmp(&a["upstream_km"].as_f64().unwrap())
                    .unwrap()
            })
            .then_with(|| a["object_type"].as_str().cmp(&b["object_type"].as_str()))
            .then_with(|| a["osm_id"].as_i64().cmp(&b["osm_id"].as_i64()))
    });
    let relation_members:Vec<_>=order.relations.iter().map(|id|{let r=&data.relations[id];json!({"id":id,
        "way_ids":r.members.iter().filter(|m|m.kind=="way").filter_map(|m|m.r#ref).collect::<Vec<_>>(),
        "node_ids":r.members.iter().filter(|m|m.kind=="node").filter_map(|m|m.r#ref).collect::<Vec<_>>()})}).collect();
    let edges: HashMap<_, _> = array(&state["graph"]["edges"])?
        .iter()
        .map(|e| {
            let pair = array(&e["nodes"])?;
            if pair.len() != 2 {
                return Err("invalid retained edge endpoints".to_string());
            }
            let (a, b) = (integer(&pair[0])?, integer(&pair[1])?);
            Ok(([a.min(b), a.max(b)], number(&e["length_m"])?))
        })
        .collect::<Result<_, String>>()?;
    let segments: Vec<_> = ids
        .windows(2)
        .zip(distances)
        .map(|(pair, distance)| {
            let length = edges
                .get(&[pair[0].min(pair[1]), pair[0].max(pair[1])])
                .ok_or("missing retained path edge")?;
            Ok(json!({"nodes":pair,"length_m":length,"start_distance_m":distance}))
        })
        .collect::<Result<_, String>>()?;
    let empty = raw::Tags::new();
    let tagged_nodes: Vec<_> = order
        .nodes
        .iter()
        .map(|id| {
            let n = &data.nodes[id];
            json!({"id":id,"lon":n.lon,"lat":n.lat,
        "tags":data.node_tags.get(id).unwrap_or(&empty)})
        })
        .collect();
    let network = execute(
        "--network-projection",
        json!({"schema_version":13,"nodes":tagged_nodes,"ways":plain_ways,
        "relations":relation_members,"main_way_ids":main_ids,"assigned_node_ids":array(&state["events"] )?.iter().map(|e|&e["node_id"]).collect::<Vec<_>>(),
        "segments":segments,"feature_specs":config.feature_specs,"network_feature_specs":config.network_feature_specs}),
    )?;
    let mut projected: Vec<_> = array(&network["events"])?
        .iter()
        .map(|e| {
            event(
                e,
                e["node_id"].clone(),
                "node",
                e["node_id"].clone(),
                e["match_method"].clone(),
            )
        })
        .collect();
    let short_segments: Vec<_> = segments
        .iter()
        .map(|s| json!({"nodes":s["nodes"],"start_distance_m":s["start_distance_m"]}))
        .collect();
    let structure_relations: Vec<_> = relation_members
        .iter()
        .map(|r| {
            let id = r["id"].as_i64().unwrap();
            let mut r = r.clone();
            r["tags"] = json!(data.relations[&id].tags);
            r
        })
        .collect();
    let structure = execute(
        "--structure-events",
        json!({"schema_version":38,"geodesic_runtime":state["geodesic_runtime"],"relations_only":false,
        "nodes":nodes,"ways":ways,"relations":structure_relations,"path":path,"segments":short_segments,
        "node_events":array(&state["events"] )?.iter().map(|e|json!({"id":e["node_id"],"kind":e["kind"]})).collect::<Vec<_>>(),
        "passages":passages.iter().map(|p|json!({"object_type":p["object_type"],"osm_id":p["osm_id"],"downstream_node_id":p["downstream_node_id"],
            "upstream_node_id":p["upstream_node_id"],"downstream_km":p["downstream_km"],"upstream_km":p["upstream_km"]})).collect::<Vec<_>>(),
        "way_rules":config.way_rules,"relation_rules":config.relation_rules}),
    )?;
    for e in array(&structure["events"])? {
        projected.push(event(
            e,
            Value::Null,
            e["object_type"]
                .as_str()
                .ok_or("missing structure object type")?,
            e["osm_id"].clone(),
            e["match_method"].clone(),
        ));
    }
    let spaces: HashSet<_> = config.whitespace.chars().collect();
    let crossing_ways: Vec<_> = ways
        .iter()
        .map(|w| {
            let mut w = w.clone();
            let tunnel = w["tags"]["tunnel"].as_str().unwrap_or("");
            let normalized = if tunnel
                .trim_matches(|c| spaces.contains(&c))
                .eq_ignore_ascii_case("culvert")
            {
                "culvert"
            } else {
                ""
            };
            w["tunnel_normalized"] = json!(normalized);
            w
        })
        .collect();
    let crossings = execute(
        "--crossings",
        json!({"schema_version":37,"geodesic_runtime":state["geodesic_runtime"],
        "main_way_ids":main_ids,"segments":short_segments,"nodes":nodes,"ways":crossing_ways}),
    )?;
    for e in array(&crossings["events"])? {
        projected.push(event(
            e,
            Value::Null,
            "way",
            e["osm_id"].clone(),
            json!("geometric_intersection"),
        ));
    }
    let updates = execute(
        "--dam-boundaries",
        json!({"schema_version":16,
        "events":projected.iter().map(|e|json!({"kind":e["kind"],"matched_node_ids":e["matched_node_ids"]})).collect::<Vec<_>>(),
        "passages":passages.iter().map(|p|json!({"object_type":p["object_type"],"osm_id":p["osm_id"],
            "downstream_node_id":p["downstream_node_id"],"downstream_km":p["downstream_km"],"upstream_km":p["upstream_km"]})).collect::<Vec<_>>()}),
    )?;
    for update in array(&updates["updates"])? {
        let e = update["event_index"]
            .as_u64()
            .ok_or("invalid dam event index")? as usize;
        let p = update["passage_index"]
            .as_u64()
            .ok_or("invalid dam passage index")? as usize;
        let passage = passages.get(p).ok_or("invalid dam passage index")?;
        let target = projected.get_mut(e).ok_or("invalid dam event index")?;
        target["km"] = passage["downstream_km"].clone();
        target["match_method"] = json!("passage_downstream_boundary");
        target["boundary_object_type"] = passage["object_type"].clone();
        target["boundary_osm_id"] = passage["osm_id"].clone();
    }
    let audit: Vec<_> = array(&network["events"])?
        .iter()
        .map(|e| {
            json!({"node_id":e["node_id"],"segment_node_ids":e["segment_node_ids"],
        "fraction":e["fraction"],"offset_squared":e["offset_squared"]})
        })
        .collect();
    state["passages"] = json!(passages);
    state["projected_events"] = json!(projected);
    state["network_projection_audit"] = json!(audit);
    Ok(state)
}
