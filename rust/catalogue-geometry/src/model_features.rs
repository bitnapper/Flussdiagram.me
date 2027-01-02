//! Passage and projected-event composition from retained native model state.
use crate::{
    pbf,
    worker_protocol::{execute, feature_step},
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    pub(super) geos_library: String,
    pub(super) geos_version: String,
    feature_specs: Vec<crate::path_events::Spec>,
    network_feature_specs: Vec<crate::path_events::Spec>,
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
fn split_area_passages(passages: Vec<Value>) -> Result<(Vec<Value>, Vec<Value>), String> {
    let (mut waters, mut events) = (Vec::new(), Vec::new());
    for p in passages {
        if let Some(kind) = crate::raw::area_event_kind(p["kind"].as_str().unwrap_or("")) {
            let mut raw = p.clone();
            raw["km"] = json!((number(&p["downstream_km"])? + number(&p["upstream_km"])?) / 2.);
            raw["kind"] = json!(kind);
            raw["label"] = json!(p["label"].as_str().unwrap_or(""));
            raw["matched_km_range"] = json!([p["downstream_km"], p["upstream_km"]]);
            events.push(event(
                &raw,
                Value::Null,
                p["object_type"].as_str().ok_or("missing area type")?,
                p["osm_id"].clone(),
                p["match_method"].clone(),
            ));
        } else {
            waters.push(p);
        }
    }
    Ok((waters, events))
}
pub(super) fn build(
    data: &pbf::Imported,
    state: &Value,
    config: Configuration,
    native: Option<&crate::graph::GraphResponse>,
) -> Result<Value, String> {
    if config.schema_version != 76 || state["schema_version"] != 1 || !state.is_object() {
        return Err("model features requires schema_version 76 and a native model state".into());
    }
    let river_id = state["river_id"].as_str();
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
    let passage_input = feature_step("passage_input", river_id, || {
        crate::model_geometry_input::passages(
            data,
            &path,
            &order.relations,
            &order.ways,
            &HashSet::new(),
            array(main_ids)?,
            |rel| river_id.is_some_and(|id| crate::graph::matches_relation(rel, id)),
        )
    })?;
    let plans = feature_step("passage_nodes", river_id, || {
        crate::passage_nodes::retained(passage_input, &data.nodes)
    })?;
    let polygon_route = feature_step("polygon_route", river_id, || {
        crate::passage_polygons::RetainedRoute::new(
            data,
            &path,
            &config.geos_library,
            &config.geos_version,
        )
    })?;
    let passages = feature_step("passage_polygons", river_id, || {
        let mut passages = Vec::new();
        for plan in plans {
            let mut passage = json!(plan.passage);
            if plan.needs_polygon {
                let id = plan.osm_id;
                let target = if plan.object_type == "way" {
                    let way = data.ways.get(&id).ok_or("unknown passage way")?;
                    json!({"object_type":"way","osm_id":id,"tags":way.tags,"node_ids":way.nodes,"members":[]})
                } else {
                    let relation = data.relations.get(&id).ok_or("unknown passage relation")?;
                    json!({"object_type":"relation","osm_id":id,"tags":relation.tags,"node_ids":[],
                    "members":relation.members.iter().map(|m|json!({"object_type":m.kind,"reference":m.r#ref,"role":m.role})).collect::<Vec<_>>()})
                };
                let result = polygon_route.passage(data, target)?;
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
        Ok(passages)
    })?;
    // Polygon plans and GEOS route state are no longer needed by later stages.
    drop(polygon_route);
    let (passages, area_events) = split_area_passages(passages)?;
    let edges: HashMap<_, _> = if let Some(g) = native {
        let steps: HashSet<_> = ids
            .windows(2)
            .map(|p| [p[0].min(p[1]), p[0].max(p[1])])
            .collect();
        g.edges
            .iter()
            .filter(|e| {
                let [a, b] = e.nodes;
                steps.contains(&[a.min(b), a.max(b)])
            })
            .map(|e| {
                let [a, b] = e.nodes;
                ([a.min(b), a.max(b)], e.length_m)
            })
            .collect()
    } else {
        array(&state["graph"]["edges"])?
            .iter()
            .map(|e| {
                let pair = array(&e["nodes"])?;
                if pair.len() != 2 {
                    return Err("invalid retained edge endpoints".to_string());
                }
                let (a, b) = (integer(&pair[0])?, integer(&pair[1])?);
                Ok(([a.min(b), a.max(b)], number(&e["length_m"])?))
            })
            .collect::<Result<_, String>>()?
    };
    let segments: Vec<_> = ids
        .windows(2)
        .zip(distances)
        .map(|(pair, distance)| {
            let length = edges
                .get(&[pair[0].min(pair[1]), pair[0].max(pair[1])])
                .ok_or("missing retained path edge")?;
            Ok(crate::network_projection::Segment {
                nodes: [pair[0], pair[1]],
                length_m: *length,
                start_distance_m: number(distance)?,
            })
        })
        .collect::<Result<_, String>>()?;
    drop(edges);
    let network = feature_step("network_projection", river_id, || {
        let main = array(main_ids)?
            .iter()
            .map(integer)
            .collect::<Result<Vec<_>, _>>()?;
        let assigned = array(&state["events"])?
            .iter()
            .map(|e| integer(&e["node_id"]))
            .collect::<Result<Vec<_>, _>>()?;
        crate::network_projection::retained(
            data,
            &main,
            &assigned,
            &segments,
            &config.feature_specs,
            &config.network_feature_specs,
        )
    })?;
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
    projected.extend(area_events);
    let short_segments: Vec<_> = segments
        .iter()
        .map(|s| json!({"nodes":s.nodes,"start_distance_m":s.start_distance_m}))
        .collect();
    drop(segments);
    let structure_input = feature_step("structure_input", river_id, || {
        crate::model_geometry_input::structures(
            data,
            json!({"schema_version":38,"geodesic_runtime":state["geodesic_runtime"],"relations_only":false,
        "path":path,"segments":short_segments,
        "node_events":array(&state["events"] )?.iter().map(|e|json!({"id":e["node_id"],"kind":e["kind"]})).collect::<Vec<_>>(),
        "passages":passages.iter().map(|p|json!({"object_type":p["object_type"],"osm_id":p["osm_id"],"downstream_node_id":p["downstream_node_id"],
            "upstream_node_id":p["upstream_node_id"],"downstream_km":p["downstream_km"],"upstream_km":p["upstream_km"]})).collect::<Vec<_>>(),
        "way_rules":config.way_rules,"relation_rules":config.relation_rules}),
        )
    })?;
    let structure = feature_step("structure_events", river_id, || {
        execute("--structure-events", structure_input)
    })?;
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
    drop(structure);
    let crossing_input = feature_step("crossing_input", river_id, || {
        crate::model_geometry_input::crossings(
            data,
            json!({"schema_version":37,"geodesic_runtime":state["geodesic_runtime"],
        "main_way_ids":main_ids,"segments":short_segments}),
            &config.whitespace,
        )
    })?;
    let crossings = feature_step("crossings", river_id, || {
        execute("--crossings", crossing_input)
    })?;
    for e in array(&crossings["events"])? {
        projected.push(event(
            e,
            Value::Null,
            "way",
            e["osm_id"].clone(),
            json!("geometric_intersection"),
        ));
    }
    drop(crossings);
    let updates = feature_step("dam_boundaries", river_id, || {
        execute(
            "--dam-boundaries",
            json!({"schema_version":16,
        "events":projected.iter().map(|e|json!({"kind":e["kind"],"matched_node_ids":e["matched_node_ids"]})).collect::<Vec<_>>(),
        "passages":passages.iter().map(|p|json!({"object_type":p["object_type"],"osm_id":p["osm_id"],
            "downstream_node_id":p["downstream_node_id"],"downstream_km":p["downstream_km"],"upstream_km":p["upstream_km"]})).collect::<Vec<_>>()}),
        )
    })?;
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
    Ok(crate::worker_protocol::model_fields([
        ("passages", Value::Array(passages)),
        ("projected_events", Value::Array(projected)),
        ("network_projection_audit", Value::Array(audit)),
    ]))
}
