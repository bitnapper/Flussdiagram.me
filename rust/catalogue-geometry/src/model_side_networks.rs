//! Retained side-network graph, proven canal edits and complete branch assembly.
use crate::{
    id_order::IdSet,
    main_path::SumMode,
    pbf, raw,
    side_paths::{self, Edge},
    worker_protocol::execute,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    #[serde(default = "reuse_metadata_default")]
    reuse_metadata: bool,
    #[serde(default = "reuse_routes_default")]
    reuse_routes: bool,
    ordering: String,
    sum_mode: String,
}
fn reuse_routes_default() -> bool {
    true
}
fn reuse_metadata_default() -> bool {
    true
}
fn array(v: &Value) -> Result<&Vec<Value>, String> {
    v.as_array()
        .ok_or_else(|| "missing side-network list".into())
}
fn id(v: &Value) -> Result<i64, String> {
    v.as_i64().ok_or_else(|| "invalid side-network ID".into())
}
fn ids(v: &Value) -> Result<Vec<i64>, String> {
    array(v)?.iter().map(id).collect()
}
fn position(v: &Value) -> Result<usize, String> {
    v.as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .ok_or_else(|| "invalid native path position".into())
}
fn candidate(c: &Value) -> Value {
    json!({"nodes":c["nodes"],"outlet":c["outlet"],"inlet":c["inlet"],"length_m":c["length_m"]})
}
pub(crate) enum ModelInput {
    CallerSupplied,
    BuildBatch,
}

fn receiver_nodes(data: &pbf::Imported, receiver: &Value) -> HashSet<i64> {
    if receiver["connection_kind"] == "continuation" {
        return HashSet::new();
    }
    let Some(id) = receiver["osm_id"].as_i64() else {
        return HashSet::new();
    };
    let mut ways = HashSet::new();
    let mut pending = Vec::new();
    match receiver["object_type"].as_str() {
        Some("relation") => pending.push(id),
        Some("way") => {
            ways.insert(id);
            if let Some(identity) = receiver["river_id"].as_str() {
                let mut relations = data.relations.values().filter(|rel| {
                    raw::waterway(rel)
                        && crate::graph::matches_relation(rel, identity)
                        && rel
                            .members
                            .iter()
                            .any(|m| m.kind == "way" && m.r#ref == Some(id))
                });
                if let Some(relation) = relations.next() {
                    if relations.next().is_none() {
                        pending.push(relation.id);
                    }
                }
            }
        }
        _ => return HashSet::new(),
    }
    let mut seen = HashSet::new();
    while let Some(id) = pending.pop() {
        if !seen.insert(id) {
            continue;
        }
        let Some(rel) = data.relations.get(&id) else {
            continue;
        };
        for member in &rel.members {
            let role = member.role.as_deref().unwrap_or("");
            if !matches!(role, "" | "main_stream" | "outer" | "inner") {
                continue;
            }
            if let Some(id) = member.r#ref {
                match member.kind.as_str() {
                    "relation" => pending.push(id),
                    "way" => {
                        ways.insert(id);
                    }
                    _ => {}
                }
            }
        }
    }
    ways.into_iter()
        .filter_map(|id| data.ways.get(&id))
        .flat_map(|way| way.nodes.iter().copied())
        .collect()
}

// After path selection, metadata and distance queries only traverse the
// directed steps of candidates and their alternatives.
fn route_steps(candidates: &[Value]) -> Result<HashSet<(i64, i64)>, String> {
    let mut steps = HashSet::new();
    for candidate in candidates {
        let alternatives = candidate.get("alternatives").and_then(Value::as_array);
        for route in std::iter::once(candidate).chain(alternatives.into_iter().flatten()) {
            for pair in array(&route["nodes"])?.windows(2) {
                steps.insert((id(&pair[0])?, id(&pair[1])?));
            }
        }
    }
    Ok(steps)
}

pub(super) fn build(
    data: &pbf::Imported,
    state: &Value,
    config: Configuration,
    input: ModelInput,
    native: Option<&crate::graph::GraphResponse>,
) -> Result<Value, String> {
    if config.schema_version != 79
        || config.ordering != "cpython_64_networkx_filtered_v1"
        || !matches!(config.sum_mode.as_str(), "plain" | "compensated")
        || state["schema_version"] != 1
        || !state.is_object()
    {
        return Err("model side networks requires schema_version 79 and native model state".into());
    }
    let path = ids(&state["positions"]["path_node_ids"])?;
    let distances = array(&state["positions"]["distances_m"])?;
    if path.is_empty()
        || path.len() != distances.len()
        || path.iter().any(|n| !data.nodes.contains_key(n))
        || distances
            .iter()
            .any(|n| !n.as_f64().is_some_and(f64::is_finite))
    {
        return Err("invalid retained side-network path".into());
    }
    let name = state["river_name"]
        .as_str()
        .ok_or("side networks require transfer composition")?;
    let mut excluded: HashSet<_> = ids(&state["transfer_way_ids"])?.into_iter().collect();
    let main_way_ids = ids(&state["graph"]["main_way_ids"])?;
    excluded.extend(main_way_ids.iter().copied());
    let context = &state["terminal_context"];
    if !context.is_null() {
        excluded.extend(ids(context
            .get("all_parent_way_ids")
            .unwrap_or(&context["way_ids"]))?);
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ways = order.ways.iter().map(|id| {
        let way = &data.ways[id];
        (*id, way.nodes.as_slice(), raw::tag(&way.tags, "waterway"))
    });
    let mut supplied = Vec::new();
    let original_edges = if let Some(g) = native {
        side_paths::OriginalEdges::Native(&g.edges)
    } else {
        supplied = array(&state["graph"]["edges"])?
            .iter()
            .map(|edge| {
                Ok(Edge {
                    a: id(&edge["nodes"][0])?,
                    b: id(&edge["nodes"][1])?,
                    length_m: edge["length_m"].as_f64().ok_or("invalid side edge")?,
                    way_ids: ids(&edge["way_ids"])?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        side_paths::OriginalEdges::Supplied(&supplied)
    };
    crate::worker_protocol::graph_checkpoint("side_edges_ready", state);
    side_paths::validate_edges(original_edges)?;
    let segments = side_paths::Segments::collect(ways, original_edges, &excluded)?;
    crate::worker_protocol::graph_checkpoint("side_segments_ready", state);
    let caller_supplied = matches!(input, ModelInput::CallerSupplied);
    // The standalone operation still validates its caller-supplied model state.
    let orient_canals = caller_supplied
        || crate::model_canals::has_adjacent_canal(data, &path, &main_way_ids, original_edges);
    let mode = if config.sum_mode == "compensated" {
        SumMode::Compensated
    } else {
        SumMode::Plain
    };
    let (direction_diagnostics, edits) = if orient_canals {
        crate::model_canals::plan(
            data,
            state,
            &path,
            segments.available(),
            mode,
            &config.sum_mode,
            original_edges,
            native,
        )?
    } else {
        (Vec::new(), Vec::new())
    };
    drop(supplied);
    let mut graph = segments.graph((!caller_supplied).then_some(path.as_slice()), &edits);
    graph.sum_mode = mode;
    crate::worker_protocol::graph_checkpoint("side_graph_ready", state);
    crate::model_canals::apply(&mut graph, edits);
    crate::worker_protocol::graph_checkpoint("side_orientation_done", state);
    let receiving = receiver_nodes(data, &state["mouth_receiver"]);
    let plans = side_paths::retained_paths(&graph, &path, &receiving)?;
    crate::worker_protocol::graph_checkpoint("side_paths_ready", state);
    let candidates = array(&plans["candidates"])?;
    // Only the standalone response exposes the entire oriented graph.
    // Batch metadata and route queries use directed steps from candidate
    // paths and their alternatives, so filter before cloning edge provenance.
    let steps = route_steps(candidates)?;
    let edges = if caller_supplied || !steps.is_empty() {
        graph.ordered_edges(|a, b| caller_supplied || steps.contains(&(a, b)))
    } else {
        Vec::new()
    };
    let caller_graph = caller_supplied.then_some(graph);
    let finish = |branches, consumed: BTreeSet<i64>| {
        let mut diagnostics = array(&plans["diagnostics"])?.clone();
        diagnostics.extend(direction_diagnostics);
        let mut updates = crate::worker_protocol::model_fields([
            ("side_network_branches", Value::Array(branches)),
            ("side_stream_way_ids", json!(consumed)),
            (
                "unresolved_side_stream_components",
                Value::Array(diagnostics),
            ),
        ]);
        if let Some(graph) = &caller_graph {
            let adjacency: Vec<_> = graph
                .order
                .iter()
                .map(|node| {
                    json!({"node":node,"successors":graph.successors(node),"predecessors":graph.predecessors(node)})
                })
                .collect();
            updates["side_network_graph"] =
                json!({"node_order":graph.order,"edges":edges,"adjacency":adjacency});
        }
        Ok(updates)
    };
    if candidates.is_empty() {
        return finish(Vec::new(), BTreeSet::new());
    }
    let groups = execute(
        "--side-groups",
        json!({"schema_version":27,"candidate_nodes":candidates.iter().map(|c|&c["nodes"]).collect::<Vec<_>>()}),
    )?;
    crate::worker_protocol::graph_checkpoint("side_groups_ready", state);
    let mut needed_ways = HashSet::new();
    let mut metadata_edges: Vec<_> = edges
        .iter()
        .filter(|e| !caller_supplied || steps.contains(&(e.a, e.b)))
        .map(|e| {
            needed_ways.extend(e.way_ids.iter().copied());
            json!({"a":e.a,"b":e.b,"way_ids":e.way_ids})
        })
        .collect();
    drop(steps);
    let mut relation_index: BTreeMap<i64, Vec<i64>> = BTreeMap::new();
    for rid in &order.relations {
        let r = &data.relations[rid];
        if raw::tag(&r.tags, "type") != "waterway" && !r.tags.contains_key("waterway") {
            continue;
        }
        let mut seen = HashSet::new();
        for wid in r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
        {
            if needed_ways.contains(&wid) && seen.insert(wid) {
                relation_index.entry(wid).or_default().push(*rid);
            }
        }
    }
    // Keep complete membership for ranking and checking the entire selected route.
    let needed_relations: HashSet<_> = relation_index.values().flatten().copied().collect();
    let mut relations: Vec<_> = order
        .relations
        .iter()
        .filter(|rid| needed_relations.contains(*rid))
        .map(|rid| {
            let r = &data.relations[rid];
            json!({"id":rid,"tags":r.tags,
                "members":r.members.iter().map(|m|json!({"object_type":m.kind,
                    "index_reference":null,"direct_reference":m.r#ref})).collect::<Vec<_>>()})
        })
        .collect();
    let mut tagged_ways: Vec<_> = order
        .ways
        .iter()
        .filter(|wid| needed_ways.contains(*wid))
        .map(|wid| json!({"id":wid,"tags":data.ways[wid].tags}))
        .collect();
    drop(needed_relations);
    drop(needed_ways);
    crate::worker_protocol::graph_checkpoint("side_metadata_ready", state);
    let nodes = crate::branch_geometry::coordinates(Vec::new(), Some(data))?;
    crate::worker_protocol::graph_checkpoint("side_nodes_ready", state);
    let main: HashSet<_> = path.iter().copied().collect();
    let mut consumed = BTreeSet::new();
    let mut branches = Vec::new();
    let mut metadata_context: Option<crate::side_metadata::Prepared> = None;
    let mut route_context = None;
    for group in array(&groups["groups"])? {
        let group_paths: Vec<_> = array(&group["candidate_indices"])?
            .iter()
            .map(|i| {
                let index = position(i)?;
                candidates
                    .get(index)
                    .ok_or_else(|| "invalid group candidate".to_string())
            })
            .collect::<Result<_, String>>()?;
        let metadata_paths:Vec<_>=group_paths.iter().map(|c|json!({"nodes":c["nodes"],"alternatives":c.get("alternatives").and_then(Value::as_array).map(|a|a.iter().map(|v|v["nodes"].clone()).collect::<Vec<_>>()).unwrap_or_default()})).collect();
        let selection = if config.reuse_metadata {
            if metadata_context.is_none() {
                let mut request = json!({"schema_version":28,"river_name":"","paths":[],
                    "relation_index":relation_index.iter().map(|(way_id,relation_ids)|json!({"way_id":way_id,"relation_ids":relation_ids})).collect::<Vec<_>>()});
                request["edges"] = Value::Array(std::mem::take(&mut metadata_edges));
                request["ways"] = Value::Array(std::mem::take(&mut tagged_ways));
                request["relations"] = Value::Array(std::mem::take(&mut relations));
                metadata_context = Some(crate::side_metadata::Prepared::prepare(request)?);
            }
            metadata_context
                .as_ref()
                .ok_or("missing side metadata context")?
                .run(name, Value::Array(metadata_paths))?
        } else {
            let mut request = json!({"schema_version":28,"river_name":name,
                "edges":metadata_edges,"ways":tagged_ways,"relations":relations,
                "relation_index":relation_index.iter().map(|(way_id,relation_ids)|json!({"way_id":way_id,"relation_ids":relation_ids})).collect::<Vec<_>>()});
            request["paths"] = Value::Array(metadata_paths);
            execute("--side-metadata", request)?
        };
        let selected_ids = ids(&selection["way_ids"])?;
        consumed.extend(selected_ids.iter().copied());
        if selection["published"] != true {
            continue;
        }
        let selected: Vec<_> = array(&selection["path_indices"])?
            .iter()
            .map(|i| {
                let index = position(i)?;
                group_paths
                    .get(index)
                    .cloned()
                    .ok_or_else(|| "invalid selected candidate".to_string())
            })
            .collect::<Result<_, String>>()?;
        let alternatives: Vec<Value> = array(&selection["alternative_indices"])?
            .iter()
            .map(|pair| {
                let pair = array(pair)?;
                if pair.len() != 2 {
                    return Err("invalid alternate pair".into());
                }
                let c = group_paths
                    .get(position(&pair[0])?)
                    .ok_or("invalid alternate owner")?;
                let a = array(&c["alternatives"])?
                    .get(position(&pair[1])?)
                    .ok_or("invalid alternate candidate")?;
                Ok(a["nodes"].clone())
            })
            .collect::<Result<_, String>>()?;
        let outlet = IdSet::from_iter(
            selected
                .iter()
                .map(|c| id(&c["outlet"]))
                .collect::<Result<Vec<_>, _>>()?,
        );
        let inlet = IdSet::from_iter(
            selected
                .iter()
                .map(|c| id(&c["inlet"]))
                .collect::<Result<Vec<_>, _>>()?,
        );
        let route = if config.reuse_routes {
            if route_context.is_none() {
                route_context = Some(crate::side_routes::Prepared::retained(
                    &edges, &path, distances,
                )?);
            }
            route_context
                .as_ref()
                .ok_or("missing side route context")?
                .run(crate::side_routes::Query {
                    paths: selected
                        .iter()
                        .map(|c| {
                            Ok(crate::side_routes::Path {
                                nodes: ids(&c["nodes"])?,
                                outlet: id(&c["outlet"])?,
                                inlet: id(&c["inlet"])?,
                                length_m: c["length_m"]
                                    .as_f64()
                                    .ok_or("invalid side route length")?,
                            })
                        })
                        .collect::<Result<Vec<_>, String>>()?,
                    alternatives: alternatives
                        .iter()
                        .map(ids)
                        .collect::<Result<Vec<_>, _>>()?,
                    outlet_order: outlet.iter().collect(),
                    inlet_order: inlet.iter().collect(),
                })?
        } else {
            execute(
                "--side-routes",
                json!({"schema_version":29,"paths":selected.iter().map(|c| candidate(c)).collect::<Vec<_>>(),
            "alternatives":alternatives,"edges":edges,"main_index":path.iter().enumerate().map(|(index,node)|json!({"node":node,"index":index})).collect::<Vec<_>>(),
            "distances":path.iter().zip(distances).map(|(node,distance_m)|json!({"node":node,"distance_m":distance_m})).collect::<Vec<_>>(),
            "outlet_order":outlet.iter().collect::<Vec<_>>(),"inlet_order":inlet.iter().collect::<Vec<_>>()}),
            )?
        };
        let junction = id(&route["junction"])?;
        let rejoin = id(&route["rejoin"])?;
        let ji = path
            .iter()
            .position(|n| *n == junction)
            .ok_or("unknown side-network junction")?;
        let ri = path
            .iter()
            .position(|n| *n == rejoin)
            .ok_or("unknown side-network rejoin")?;
        let representative = selected
            .get(position(&route["representative_index"])?)
            .ok_or("invalid representative")?;
        let side_path = selected
            .get(position(&route["side_path_index"])?)
            .ok_or("invalid side path")?;
        let side = crate::branch_geometry::side(
            &nodes,
            &path,
            junction,
            &ids(&side_path["nodes"])?,
            &main,
        )?;
        let outlet_ids = ids(&selection["outlet_way_ids"])?;
        let way_id = outlet_ids
            .first()
            .or_else(|| selected_ids.first())
            .ok_or("empty side-network identity")?;
        let metadata = &selection["metadata"];
        let relation_id = &selection["relation_id"];
        let river_id = metadata["wikidata_id"]
            .as_str()
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .or_else(|| relation_id.as_i64().map(|id| format!("R{id}")));
        let point = &data.nodes.at(&junction);
        branches.push(json!({"way_id":way_id,"way_ids":selected_ids,"relation_id":relation_id,"wikidata_id":metadata["wikidata_id"],"river_id":river_id,
            "kind":"side_stream","label":metadata["label"],"junction_node_id":junction,"junction_km":distances[ji].as_f64().unwrap()/1000.,
            "junction_lon":point.lon,"junction_lat":point.lat,"side":side,"rejoin_node_id":rejoin,"rejoin_km":distances[ri].as_f64().unwrap()/1000.,
            "waterway_type":metadata["waterway_type"],"ref":metadata["ref"],"path_node_ids":representative["nodes"],
            "path_length_km":representative["length_m"].as_f64().ok_or("invalid representative length")?/1000.,"side_paths":route["side_paths"],
            "connections":route["connections"],"name_source":metadata["name_source"]}));
    }
    finish(branches, consumed)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    #[test]
    fn route_steps_include_alternatives_and_preserve_direction() {
        let candidates = [
            json!({"nodes":[1,2,3],"alternatives":[{"nodes":[1,4,3]}]}),
            json!({"nodes":[2,3,5]}),
        ];
        assert_eq!(
            route_steps(&candidates).unwrap(),
            HashSet::from([(1, 2), (2, 3), (1, 4), (4, 3), (3, 5)])
        );
    }

    #[test]
    fn receiving_relation_uses_its_main_ways_but_not_its_tributaries() {
        let ways = [(10, [2, 3]), (11, [3, 4]), (12, [3, 5])]
            .into_iter()
            .map(|(id, nodes)| {
                (
                    id,
                    raw::RawWay {
                        id,
                        nodes: nodes.to_vec().into(),
                        tags: Default::default(),
                        name_key: Default::default(),
                    },
                )
            })
            .collect();
        let receiver = serde_json::from_value(json!({
            "id": 20,
            "tags": {"type":"waterway", "waterway":"river"},
            "members": [
                {"type":"way", "ref":10, "role":"main_stream"},
                {"type":"way", "ref":11},
                {"type":"way", "ref":12, "role":"tributary"}
            ]
        }))
        .unwrap();
        let data = pbf::Imported {
            nodes: Default::default(),
            node_tags: HashMap::new(),
            ways,
            relations: HashMap::from([(20, receiver)]),
            tag_orders: None,
            order: None,
        };
        let mouth = json!({"object_type":"way","osm_id":10,"river_id":"R20"});
        assert_eq!(receiver_nodes(&data, &mouth), HashSet::from([2, 3, 4]));
        let mouth = json!({"object_type":"relation","osm_id":20,"connection_kind":"continuation"});
        assert!(receiver_nodes(&data, &mouth).is_empty());
    }
}
