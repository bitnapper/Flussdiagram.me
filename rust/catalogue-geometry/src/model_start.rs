//! First composed model phases from an already imported native dataset.
//! The full graph and intermediate results stay in the worker's retained state.
use crate::{graph, id_order::IdSet, pbf, raw, worker_protocol::execute};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    schema_version: u32,
    river_id: String,
    geodesic_runtime: crate::proj_geod::Runtime,
    ordering: String,
    sum_mode: String,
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
pub(crate) fn prove_terminal(
    data: &pbf::Imported,
    graph: &graph::GraphResponse,
    main: &Value,
    path: &[i64],
) -> Result<(Value, Value), String> {
    if path.is_empty() {
        return Err("empty terminal proof path".into());
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let main_nodes = integers(&main["node_order"])?;
    let mut seen = HashSet::new();
    let mut main_edges = Vec::new();
    for (node, neighbors) in main_nodes.iter().zip(
        main["adjacency"]
            .as_array()
            .ok_or("missing native adjacency")?,
    ) {
        for neighbor in neighbors.as_array().ok_or("invalid native adjacency")? {
            let other = neighbor["node"].as_i64().ok_or("missing native neighbor")?;
            if seen.insert([(*node).min(other), (*node).max(other)]) {
                main_edges.push([*node, other]);
            }
        }
    }
    let mut terminals = [BTreeSet::new(), BTreeSet::new()];
    for edge in &graph.edges {
        for (index, node) in [path[0], *path.last().ok_or("empty native main path")?]
            .into_iter()
            .enumerate()
        {
            if edge.nodes.contains(&node) {
                terminals[index].extend(edge.way_ids.difference(&graph.main_way_ids).copied());
            }
        }
    }
    let ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| {
            let way = &data.ways[id];
            json!({"id":way.id,"nodes":way.nodes,"tags":way.tags})
        })
        .collect();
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
        relations.push(json!({"id":id,"tags":relation.tags,
            "main_way_ids":main_members.iter().collect::<Vec<_>>(),"member_way_ids":members.iter().collect::<Vec<_>>()}));
    }
    let terminal = execute(
        "--terminal-context",
        json!({"schema_version":10,"path":path,
        "main_nodes":main_nodes,"main_edges":main_edges,"main_way_ids":graph.main_way_ids,
        "terminal_way_ids":terminals,"existing_nodes":order.nodes,"ways":ways,
        "relations":relations,"memberships":memberships.into_iter().map(|(way_id,relation_ids)|
            json!({"way_id":way_id,"relation_ids":relation_ids})).collect::<Vec<_>>()}),
    )?;
    let mut context = terminal["context"].clone();
    let mut diagnostics = terminal["diagnostics"].clone();
    let area = |node, mode| terminal_area(data, &graph.main_way_ids, node, mode);
    if terminal["has_candidates"] == true {
        for node in [path[0], *path.last().unwrap()] {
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
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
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
    let relations:Vec<_>=order.relations.iter().map(|id| {let r=&data.relations[id];json!({"id":id,"tags":r.tags,
        "members":r.members.iter().map(|m|json!({"object_type":m.kind,"reference":m.r#ref,"role":m.role})).collect::<Vec<_>>()})}).collect();
    execute(
        "--terminal-waterbodies",
        json!({"schema_version":19,"mode":mode,"node_id":node,
        "main_way_ids":main_way_ids,"nodes":nodes,"ways":ways,"relations":relations}),
    )
}

pub(super) fn build(data: &pbf::Imported, config: Configuration) -> Result<Value, String> {
    if config.schema_version != 75 {
        return Err("dataset model start requires schema_version 75".into());
    }
    let graph = graph::build(data, &config.river_id, Some(&config.geodesic_runtime))?;
    let main = execute(
        "--graph-main-path",
        json!({"schema_version":74,
        "graph":graph,"ordering":config.ordering,"sum_mode":config.sum_mode}),
    )?;
    let path = integers(&main["selection"]["path_node_ids"])?;
    let (context, diagnostics) = prove_terminal(data, &graph, &main, &path)?;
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
    let events = execute(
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
    Ok(
        json!({"schema_version":1,"river_id":config.river_id,"geodesic_runtime":config.geodesic_runtime,"graph":graph,"main":main,
        "terminal_context":context,"terminal_diagnostics":diagnostics,"positions":positions,
        "events":events["events"],"source_waterbody":source_candidates.first(),
        "source_waterbody_candidates":source_candidates,"mouth_waterbody":mouth_candidates.first()}),
    )
}
