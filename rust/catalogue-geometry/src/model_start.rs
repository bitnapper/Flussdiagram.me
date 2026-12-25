//! First composed model phases from an already imported native dataset.
//! The full graph and intermediate results stay in the worker's retained state.
use crate::{graph, id_order::IdSet, main_path, pbf, raw, worker_protocol::execute};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    river_id: String,
    geodesic_runtime: crate::proj_geod::Runtime,
    ordering: main_path::IdOrdering,
    sum_mode: main_path::SumMode,
    feature_specs: Value,
}
fn integers(value: &Value) -> Result<Vec<i64>, String> {
    value
        .as_array()
        .ok_or("expected native ID list")?
        .iter()
        .map(|v| v.as_i64().ok_or_else(|| "invalid native ID".into()))
        .collect()
}
pub(crate) fn terminal_proof(
    data: &pbf::Imported,
    edges: &[graph::Edge],
    main_way_ids: &BTreeSet<i64>,
    main: &main_path::GraphSelection,
    path: &[i64],
    input: ModelInput,
) -> Result<(Value, Value), String> {
    let (Some(&first), Some(&last)) = (path.first(), path.last()) else {
        return Err("empty terminal proof path".into());
    };
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let endpoints = [first, last];
    let mut terminals = [BTreeSet::new(), BTreeSet::new()];
    for edge in edges {
        for (ways, node) in terminals.iter_mut().zip(endpoints) {
            if edge.nodes.contains(&node) {
                ways.extend(
                    edge.way_ids
                        .iter()
                        .copied()
                        .filter(|id| !main_way_ids.contains(id)),
                );
            }
        }
    }
    // A shared parent relation must have a connecting Way at each end.
    if !matches!(input, ModelInput::CallerSupplied) && terminals.iter().any(BTreeSet::is_empty) {
        return Ok((Value::Null, json!([])));
    }
    let main_nodes = main.node_order.clone();
    let mut seen = HashSet::new();
    let mut main_edges = Vec::new();
    for (node, neighbors) in main_nodes.iter().zip(&main.adjacency) {
        for neighbor in neighbors {
            let other = neighbor.node;
            if seen.insert([(*node).min(other), (*node).max(other)]) {
                main_edges.push([*node, other]);
            }
        }
    }
    let mut memberships: BTreeMap<i64, Vec<i64>> = BTreeMap::new();
    let mut relations = Vec::new();
    for id in &order.relations {
        let relation = &data.relations[id];
        // This index intentionally includes all waterway-tagged relations,
        // exactly like water_features.waterway_relation_index.
        if raw::tag(&relation.tags, "type") != "waterway" && !relation.tags.contains_key("waterway")
        {
            continue;
        }
        let members = IdSet::from_iter(
            relation
                .members
                .iter()
                .filter(|m| m.kind == "way")
                .filter_map(|m| m.r#ref),
        );
        let main_members = IdSet::from_iter(
            relation
                .members
                .iter()
                .filter(|m| {
                    m.kind == "way"
                        && matches!(m.role.as_deref(), None | Some("") | Some("main_stream"))
                })
                .filter_map(|m| m.r#ref),
        );
        for way in members.iter() {
            memberships.entry(way).or_default().push(*id);
        }
        relations.push(crate::stem::Relation {
            id: *id,
            tags: relation.tags.clone(),
            main_way_ids: main_members.iter().collect(),
            member_way_ids: members.iter().collect(),
        });
    }
    let terminal = crate::stem::terminal_retained(
        data,
        crate::stem::TerminalRequest {
            schema_version: 10,
            path: path.to_vec(),
            main_nodes,
            main_edges,
            main_way_ids: main_way_ids.iter().copied().collect(),
            terminal_way_ids: terminals.map(|ids| ids.into_iter().collect()),
            existing_nodes: Vec::new(),
            ways: Vec::new(),
            relations,
            memberships: memberships
                .into_iter()
                .map(|(way_id, relation_ids)| crate::stem::Membership {
                    way_id,
                    relation_ids,
                })
                .collect(),
        },
    )?;
    let mut context = terminal["context"].clone();
    let mut diagnostics = terminal["diagnostics"].clone();
    let area = |node, mode| terminal_area(data, main_way_ids, node, mode);
    if terminal["has_candidates"] == true {
        for node in endpoints {
            if !area(node, "mouth")?["candidates"]
                .as_array()
                .ok_or("missing area candidates")?
                .is_empty()
            {
                context = Value::Null;
                diagnostics = json!([]);
                break;
            }
        }
    }
    Ok((context, diagnostics))
}

pub(crate) fn terminal_area(
    data: &pbf::Imported,
    main_way_ids: &BTreeSet<i64>,
    node: i64,
    mode: &str,
) -> Result<Value, String> {
    crate::terminal_waterbodies::retained(data, main_way_ids, node, mode)
}

#[derive(Clone, Copy)]
pub(crate) enum ModelInput {
    CallerSupplied,
    BuildBatch,
    Native,
}

pub(super) fn build(
    data: &pbf::Imported,
    config: Configuration,
    input: ModelInput,
    empty_main_reason: &mut Option<&'static str>,
) -> Result<(Value, Option<graph::GraphResponse>), String> {
    if config.schema_version != 75 {
        return Err("dataset model start requires schema_version 75".into());
    }
    let graph = graph::build(data, &config.river_id, Some(&config.geodesic_runtime))?;
    crate::worker_protocol::start_checkpoint("graph_built", &config.river_id);
    *empty_main_reason = graph.empty_main_reason;
    let main = main_path::from_graph(&graph, config.ordering, config.sum_mode)?;
    crate::worker_protocol::start_checkpoint("main_selected", &config.river_id);
    let path = main.path().to_vec();
    let (context, diagnostics) =
        terminal_proof(data, &graph.edges, &graph.main_way_ids, &main, &path, input)?;
    let main = matches!(input, ModelInput::CallerSupplied).then_some(main);
    let area = |node, mode| terminal_area(data, &graph.main_way_ids, node, mode);
    let edge_lengths: HashMap<_, _> = graph
        .edges
        .iter()
        .map(|edge| {
            let [a, b] = edge.nodes;
            ([a.min(b), a.max(b)], edge.length_m)
        })
        .collect();
    let lengths: Vec<_> = path
        .windows(2)
        .map(|pair| {
            edge_lengths
                .get(&[pair[0].min(pair[1]), pair[0].max(pair[1])])
                .copied()
                .ok_or("missing native path edge")
        })
        .collect::<Result<_, _>>()?;
    drop(edge_lengths);
    let positions = execute(
        "--stem-positions",
        json!({"schema_version":11,"path":path,
        "edge_lengths_m":lengths,"terminal_mouth_node_id":context.get("mouth_node_id")}),
    )?;
    let oriented = integers(&positions["path_node_ids"])?;
    let distances = positions["distances_m"]
        .as_array()
        .ok_or("missing native distances")?;
    let empty = raw::Tags::new();
    let mut events = execute(
        "--path-events",
        json!({"schema_version":12,"feature_specs":config.feature_specs,
        "nodes":oriented.iter().zip(distances).map(|(node,distance)|json!({"id":node,"distance_m":distance,
            "tags":data.node_tags.get(node).unwrap_or(&empty)})).collect::<Vec<_>>()}),
    )?;
    let source_areas = area(*oriented.last().ok_or("empty oriented path")?, "source")?;
    let source_candidates = source_areas["candidates"]
        .as_array()
        .ok_or("missing source candidates")?;
    let mouth_areas = area(oriented[0], "mouth")?;
    let mouth_candidates = mouth_areas["candidates"]
        .as_array()
        .ok_or("missing mouth candidates")?;
    crate::worker_protocol::start_checkpoint("before_graph_state", &config.river_id);
    let mut state = json!({"schema_version":1,"river_id":config.river_id,"geodesic_runtime":config.geodesic_runtime,"graph":null,
        "terminal_context":null,"terminal_diagnostics":null,"positions":null,
        "events":null,"source_waterbody":source_candidates.first(),
        "source_waterbody_candidates":source_candidates,"mouth_waterbody":mouth_candidates.first()});
    state["terminal_context"] = context;
    state["terminal_diagnostics"] = diagnostics;
    state["positions"] = positions;
    state["events"] = events["events"].take();
    if let Some(main) = main {
        state["main"] = serde_json::to_value(main).map_err(|e| e.to_string())?;
    }
    let native = if matches!(input, ModelInput::Native) {
        state["graph"] = graph.model_metadata();
        Some(graph)
    } else {
        state["graph"] = serde_json::to_value(graph).map_err(|e| e.to_string())?;
        None
    };
    Ok((state, native))
}
