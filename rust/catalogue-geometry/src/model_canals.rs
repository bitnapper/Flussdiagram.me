//! Compose proven returning-canal orientation without Python graph preparation.
use crate::{
    graph::GraphResponse,
    id_order::IdSet,
    pbf,
    side_paths::{Edge, Graph},
    worker_protocol::execute,
};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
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
fn main_edges(main: &Value) -> Result<Vec<Value>, String> {
    let nodes = ids(&main["node_order"])?;
    let mut seen = HashSet::new();
    let mut edges = Vec::new();
    for (node, neighbors) in nodes.iter().zip(
        main["adjacency"]
            .as_array()
            .ok_or("missing canal adjacency")?,
    ) {
        for n in neighbors.as_array().ok_or("invalid canal adjacency")? {
            let other = n["node"].as_i64().ok_or("invalid canal neighbor")?;
            if seen.insert(key(*node, other)) {
                edges.push(json!({"a":node,"b":other,"length_m":n["length_m"],"way_ids":[]}));
            }
        }
    }
    Ok(edges)
}
fn forced(main: &Value, mouth: i64, sum_mode: &str) -> Result<Vec<i64>, String> {
    let value = execute(
        "--main-path",
        json!({"schema_version":39,"forced_mouth":mouth,
        "components":[{"node_order":main["node_order"],"adjacency":main["adjacency"]}],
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
    edges: &[Edge],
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

pub(crate) fn orient(
    data: &pbf::Imported,
    state: &Value,
    path: &[i64],
    graph: &mut Graph,
    sum_mode: &str,
) -> Result<Vec<Value>, String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    // Canal candidates start from a way tagged as a canal at the main path.
    if !has_canal(data) {
        return Ok(Vec::new());
    }
    let ways: Vec<_> = order
        .ways
        .iter()
        .map(|id| {
            let w = &data.ways[id];
            json!({"id":id,"nodes":w.nodes,"tags":w.tags,"name_key":w.name_key})
        })
        .collect();
    let relations: Vec<_> = order
        .relations
        .iter()
        .map(|id| {
            let r = &data.relations[id];
            json!({"id":id,"tags":r.tags,"members":r.members})
        })
        .collect();
    let mut memberships = serde_json::Map::new();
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
                memberships
                    .entry(w.to_string())
                    .or_insert_with(|| json!([]))
                    .as_array_mut()
                    .unwrap()
                    .push(json!(id));
            }
        }
    }
    let result_edges:Vec<_>=state["graph"]["edges"].as_array().ok_or("missing retained graph edges")?.iter().map(|e|json!({"a":e["nodes"][0],"b":e["nodes"][1],"length_m":e["length_m"],"way_ids":e["way_ids"]})).collect();
    let available: BTreeSet<_> = graph
        .edges
        .iter()
        .flat_map(|e| e.way_ids.iter().copied())
        .collect();
    let prepared = execute(
        "--canal-orientation",
        json!({"schema_version":40,"mode":"prepare","ways":ways,"relations":relations,
        "memberships":memberships,"main_way_ids":state["graph"]["main_way_ids"],"main_path":path,
        "result_edges":result_edges,"available_way_ids":available}),
    )?;
    let provenance: HashMap<_, _> = state["graph"]["edges"]
        .as_array()
        .ok_or("missing retained graph edges")?
        .iter()
        .map(|edge| {
            let a = edge["nodes"][0]
                .as_i64()
                .ok_or("invalid retained graph edge")?;
            let b = edge["nodes"][1]
                .as_i64()
                .ok_or("invalid retained graph edge")?;
            Ok((key(a, b), edge))
        })
        .collect::<Result<_, String>>()?;
    let mut diagnostics = Vec::new();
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
        let mut seen = HashSet::new();
        let mut edge_order = Vec::new();
        for id in history.iter() {
            if let Some(w) = data.ways.get(&id) {
                for p in w.nodes.windows(2) {
                    let k = key(p[0], p[1]);
                    if provenance.contains_key(&k) && seen.insert(k) {
                        edge_order.push(k);
                    }
                }
            }
        }
        if edge_order.is_empty() {
            continue;
        }
        let mut snapshot = state["graph"].clone();
        snapshot["main_way_ids"] = json!(canal_ids);
        snapshot["main_way_parts"] = parts.clone();
        snapshot["main_edge_keys"] = json!(seen.iter().copied().collect::<BTreeSet<_>>());
        snapshot["main_edge_order"] = json!(edge_order);
        let selected: HashSet<_> = canal_ids.iter().copied().collect();
        for e in snapshot["edges"].as_array_mut().unwrap() {
            e["is_main"] = json!(ids(&e["way_ids"])?.iter().any(|id| selected.contains(id)));
        }
        let main = execute(
            "--graph-main-path",
            json!({"schema_version":74,"graph":snapshot,
            "ordering":"cpython_64_networkx_filtered_v1","sum_mode":sum_mode}),
        )?;
        let mut edges = main_edges(&main)?;
        // Selected main edges retain the complete original Way provenance.
        for e in &mut edges {
            let pair = key(e["a"].as_i64().unwrap(), e["b"].as_i64().unwrap());
            let raw = provenance.get(&pair).ok_or("missing canal edge")?;
            e["way_ids"] = raw["way_ids"].clone();
        }
        let inspected = execute(
            "--canal-orientation",
            json!({"schema_version":40,"mode":"inspect","way_ids":canal_ids,
            "main_nodes":path,"node_order":main["node_order"],"edges":edges}),
        )?;
        let endpoints = ids(&inspected["endpoints"])?;
        if endpoints.is_empty() {
            continue;
        }
        let canal_path = forced(&main, endpoints[0], sum_mode)?;
        if canal_path.len() < 2 {
            continue;
        }
        let typed: GraphResponse = serde_json::from_value(snapshot).map_err(|e| e.to_string())?;
        let (context, _) = crate::model_start::prove_terminal(data, &typed, &main, &canal_path)?;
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
    Ok(diagnostics)
}
