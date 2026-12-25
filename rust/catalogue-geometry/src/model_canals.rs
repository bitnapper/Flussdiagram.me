//! Compose proven returning-canal orientation without Python graph preparation.
use crate::{
    graph::GraphResponse,
    id_order::IdSet,
    pbf,
    side_paths::{Edge, Graph, OriginalEdges},
    worker_protocol::execute,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
fn ids(v: &Value) -> Result<Vec<i64>, String> {
    v.as_array()
        .ok_or("missing canal ID list")?
        .iter()
        .map(|n| n.as_i64().ok_or_else(|| "invalid canal ID".into()))
        .collect()
}
fn key(a: i64, b: i64) -> [i64; 2] {
    [a.min(b), a.max(b)]
}
fn main_edges(main: &crate::main_path::GraphSelection) -> Vec<Value> {
    let mut seen = HashSet::new();
    let mut edges = Vec::new();
    for (node, neighbors) in main.node_order.iter().zip(&main.adjacency) {
        for n in neighbors {
            if seen.insert(key(*node, n.node)) {
                edges.push(json!({"a":node,"b":n.node,"length_m":n.length_m,"way_ids":[]}));
            }
        }
    }
    edges
}
fn forced(
    main: &crate::main_path::GraphSelection,
    mouth: i64,
    sum_mode: &str,
) -> Result<Vec<i64>, String> {
    let value = execute(
        "--main-path",
        json!({"schema_version":39,"forced_mouth":mouth,
        "components":[{"node_order":main.node_order,"adjacency":main.adjacency}],
        "directed_votes":[],"sum_mode":sum_mode}),
    )?;
    ids(&value["path_node_ids"])
}
fn has_canal(data: &pbf::Imported) -> bool {
    data.ways
        .values()
        .any(|way| crate::raw::tag(&way.tags, "waterway") == "canal")
}

pub(super) fn has_adjacent_canal(
    data: &pbf::Imported,
    path: &[i64],
    main_way_ids: &[i64],
    edges: OriginalEdges<'_>,
) -> bool {
    if !has_canal(data) {
        return false;
    }
    let main_nodes: HashSet<_> = path.iter().copied().collect();
    let main_ways: HashSet<_> = main_way_ids.iter().copied().collect();
    edges.iter().any(|edge| {
        (main_nodes.contains(&edge.a) || main_nodes.contains(&edge.b))
            && edge
                .way_ids
                .iter()
                .any(|id| crate::canal_orientation::is_non_main_canal(data, &main_ways, *id))
    })
}

pub(crate) fn plan(
    data: &pbf::Imported,
    state: &Value,
    path: &[i64],
    available: HashSet<i64>,
    mode: crate::main_path::SumMode,
    original_edges: OriginalEdges<'_>,
    native: Option<&crate::graph::GraphResponse>,
) -> Result<(Vec<Value>, Vec<Edge>), String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    // Canal candidates start from a way tagged as a canal at the main path.
    if !has_canal(data) {
        return Ok((Vec::new(), Vec::new()));
    }
    let mut memberships: HashMap<i64, Vec<i64>> = HashMap::new();
    for id in &order.relations {
        let r = &data.relations[id];
        if crate::raw::tag(&r.tags, "type") != "waterway" && !r.tags.contains_key("waterway") {
            continue;
        }
        let mut seen = HashSet::new();
        for w in r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
        {
            if seen.insert(w) {
                memberships.entry(w).or_default().push(*id);
            }
        }
    }
    crate::worker_protocol::graph_checkpoint("canal_input_ready", state);
    let prepared = crate::canal_orientation::prepare_retained(
        data,
        order,
        &memberships,
        &ids(&state["graph"]["main_way_ids"])?,
        path,
        original_edges,
        &available,
    )?;
    drop(memberships);
    drop(available);
    crate::worker_protocol::graph_checkpoint("canal_candidates_ready", state);
    if prepared["candidates"].as_array().is_some_and(Vec::is_empty) {
        return Ok((Vec::new(), Vec::new()));
    }
    // Native model start already validated the graph. The standalone
    // operation deserializes and checks its supplied topology only once.
    let supplied;
    let typed = match native {
        Some(g) => g,
        None => {
            supplied = GraphResponse::deserialize(&state["graph"]).map_err(|e| e.to_string())?;
            crate::main_path::validate_canal_input(&supplied)?;
            &supplied
        }
    };
    let mut diagnostics = Vec::new();
    let mut changes = Vec::new();

    for candidate in prepared["candidates"]
        .as_array()
        .ok_or("missing native canal candidates")?
    {
        let canal_ids = ids(&candidate["way_ids"])?;
        let parts = &candidate["main_way_parts"];
        let history = if parts.is_null() {
            IdSet::from_iter(canal_ids.iter().copied())
        } else {
            let direct = IdSet::from_iter(ids(&parts["direct"])?);
            let excluded = ids(&parts["excluded"])?.into_iter().collect();
            direct
                .difference(&excluded)
                .union(&IdSet::from_iter(ids(&parts["included"])?))
        };
        let main_way_ids: std::collections::BTreeSet<_> = canal_ids.iter().copied().collect();
        // Keep only the canal's edges. A shared edge still references all
        // original way IDs, which are needed by inspection and orientation.
        let provenance: HashMap<_, _> = typed
            .edges
            .iter()
            .filter(|edge| edge.way_ids.iter().any(|id| main_way_ids.contains(id)))
            .map(|edge| (key(edge.nodes[0], edge.nodes[1]), edge))
            .collect();
        let pairs =
            Vec::<[i64; 2]>::deserialize(&candidate["edge_pairs"]).map_err(|e| e.to_string())?;
        let expected: HashSet<_> = pairs.into_iter().collect();
        let mut seen = HashSet::new();
        let mut edge_order = Vec::new();
        for id in history.iter() {
            if let Some(w) = data.ways.get(&id) {
                for p in w.nodes.windows(2) {
                    let k = key(p[0], p[1]);
                    if expected.contains(&k) && seen.insert(k) {
                        edge_order.push(k);
                    }
                }
            }
        }
        if edge_order.is_empty() {
            continue;
        }
        crate::worker_protocol::graph_checkpoint("canal_before_snapshot", state);
        if provenance.len() != seen.len() || !seen.iter().all(|k| provenance.contains_key(k)) {
            return Err("invalid retained graph order or main edge partition".into());
        }
        crate::worker_protocol::graph_checkpoint("canal_snapshot_ready", state);
        let main = crate::main_path::select_partition(
            typed,
            &edge_order,
            provenance
                .iter()
                .map(|(k, edge)| (*k, edge.length_m))
                .collect(),
            mode,
        )?;
        let mut edges = main_edges(&main);
        // Selected main edges retain the complete original Way provenance.
        for e in &mut edges {
            let pair = key(e["a"].as_i64().unwrap(), e["b"].as_i64().unwrap());
            let raw = provenance.get(&pair).ok_or("missing canal edge")?;
            e["way_ids"] = json!(raw.way_ids);
        }
        let inspected = execute(
            "--canal-orientation",
            json!({"schema_version":40,"mode":"inspect","way_ids":canal_ids,
            "main_nodes":path,"node_order":main.node_order,"edges":edges}),
        )?;
        let endpoints = ids(&inspected["endpoints"])?;
        if endpoints.is_empty() {
            continue;
        }
        let sum_mode = match mode {
            crate::main_path::SumMode::Plain => "plain",
            crate::main_path::SumMode::Compensated => "compensated",
        };
        let canal_path = forced(&main, endpoints[0], sum_mode)?;
        if canal_path.len() < 2 {
            continue;
        }
        let (context, _) = crate::model_start::terminal_proof(
            data,
            &typed.edges,
            &main_way_ids,
            &main,
            &canal_path,
            crate::model_start::ModelInput::CallerSupplied,
        )?;
        if context.is_null() {
            continue;
        }
        let upstream = forced(
            &main,
            context["mouth_node_id"]
                .as_i64()
                .ok_or("missing canal mouth")?,
            sum_mode,
        )?;
        // Finish only checks membership of the receiver and geometry of the canal.
        let mut required = main_way_ids;
        required.extend(ids(&context["way_ids"])?);
        let ways: Vec<_> = required.iter().filter_map(|id| data.ways.get(id)).collect();
        let plan = execute(
            "--canal-orientation",
            json!({"schema_version":40,"mode":"finish","canal_id":candidate["canal_id"],
            "way_ids":canal_ids,"ways":ways,"main_way_ids":state["graph"]["main_way_ids"],"main_path":path,
            "context":{"relation_id":context["relation_id"],"source_node_id":context["source_node_id"],
                "mouth_node_id":context["mouth_node_id"],"way_ids":context["way_ids"]},"upstream_path":upstream,"edges":edges}),
        )?;
        diagnostics.extend(
            plan["diagnostics"]
                .as_array()
                .ok_or("missing canal diagnostics")?
                .iter()
                .cloned(),
        );
        let edits: Vec<Edge> =
            serde_json::from_value(plan["edits"].clone()).map_err(|e| e.to_string())?;
        changes.extend(edits);
    }
    Ok((diagnostics, changes))
}

pub(super) fn apply(graph: &mut Graph, edits: Vec<Edge>) {
    for edit in edits {
        let ids: HashSet<_> = edit.way_ids.iter().copied().collect();
        for (a, b) in [(edit.a, edit.b), (edit.b, edit.a)] {
            if let Some(&index) = graph.lookup.get(&(a, b)) {
                graph.edges[index].way_ids.retain(|id| !ids.contains(id));
                if graph.edges[index].way_ids.is_empty() {
                    graph.remove(a, b);
                }
            }
        }
        graph.add(edit);
    }
}
