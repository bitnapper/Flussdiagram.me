//! Prove inverse canal eligibility and emit precise temporary graph edits.
use crate::{graph, pbf, raw};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edge {
    a: i64,
    b: i64,
    way_ids: Vec<i64>,
    length_m: f64,
}
fn key(a: i64, b: i64) -> (i64, i64) {
    if a < b {
        (a, b)
    } else {
        (b, a)
    }
}
fn identity(r: &raw::Relation) -> String {
    r.tags
        .get("wikidata")
        .filter(|s| !s.is_empty())
        .cloned()
        .unwrap_or_else(|| format!("R{}", r.id))
}
pub(crate) fn is_non_main_canal(
    data: &pbf::Imported,
    main_ways: &HashSet<i64>,
    way_id: i64,
) -> bool {
    !main_ways.contains(&way_id)
        && data
            .ways
            .get(&way_id)
            .is_some_and(|way| raw::tag(&way.tags, "waterway") == "canal")
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Prepare {
    schema_version: u32,
    mode: String,
    ways: Vec<raw::RawWay>,
    relations: Vec<raw::Relation>,
    memberships: HashMap<i64, Vec<i64>>,
    main_way_ids: Vec<i64>,
    main_path: Vec<i64>,
    result_edges: Vec<Edge>,
    available_way_ids: Vec<i64>,
}
fn prepare(r: Prepare) -> Result<Value, String> {
    if r.schema_version != 40 || r.mode != "prepare" {
        return Err("invalid canal preparation schema".into());
    }
    let order = pbf::DatasetOrder {
        nodes: vec![],
        ways: r.ways.iter().map(|w| w.id).collect(),
        relations: r.relations.iter().map(|r| r.id).collect(),
    };
    let mut data = pbf::Imported {
        nodes: HashMap::new(),
        ways: HashMap::new(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: None,
    };
    for w in r.ways {
        if data.ways.insert(w.id, w).is_some() {
            return Err("duplicate canal way".into());
        }
    }
    for rel in r.relations {
        if data.relations.insert(rel.id, rel).is_some() {
            return Err("duplicate canal relation".into());
        }
    }
    if r.memberships
        .values()
        .flatten()
        .any(|id| !data.relations.contains_key(id))
    {
        return Err("unknown indexed canal relation".into());
    }
    let main: HashSet<_> = r.main_way_ids.iter().copied().collect();
    let nodes: HashSet<_> = r.main_path.iter().copied().collect();
    let mut adjacent = HashSet::new();
    let mut existing = HashSet::new();
    for e in r.result_edges {
        if e.a == e.b
            || !e.length_m.is_finite()
            || e.length_m < 0.
            || !existing.insert(key(e.a, e.b))
        {
            return Err("invalid result edge".into());
        }
        if nodes.contains(&e.a) || nodes.contains(&e.b) {
            adjacent.extend(
                e.way_ids
                    .into_iter()
                    .filter(|id| is_non_main_canal(&data, &main, *id)),
            );
        }
    }
    let mut targets = BTreeSet::new();
    let mut uncovered = HashSet::new();
    for wid in &adjacent {
        let rels: Vec<_> = r
            .memberships
            .get(wid)
            .into_iter()
            .flatten()
            .map(|id| &data.relations[id])
            .filter(|r| raw::tag(&r.tags, "waterway") == "canal")
            .collect();
        if !rels.is_empty() {
            targets.extend(rels.into_iter().map(identity));
        } else if let Some(q) = data.ways[wid]
            .tags
            .get("wikidata")
            .filter(|s| !s.is_empty())
        {
            targets.insert(q.clone());
        } else {
            uncovered.insert(*wid);
        }
    }
    if !uncovered.is_empty() {
        let related: HashSet<_> = data
            .relations
            .values()
            .filter(|r| raw::waterway(r))
            .flat_map(|r| raw::walk(r.id, &data.relations, false).0)
            .collect();
        let candidates: HashSet<_> = data
            .ways
            .iter()
            .filter(|(id, w)| {
                !related.contains(id)
                    && raw::tag(&w.tags, "wikidata").is_empty()
                    && raw::tag(&w.tags, "waterway") == "canal"
                    && !w.name_key.is_empty()
                    && w.nodes.len() >= 2
            })
            .map(|(id, _)| *id)
            .collect();
        let mut ports: HashMap<(&str, i64), Vec<i64>> = HashMap::new();
        for id in &candidates {
            let w = &data.ways[id];
            for n in &w.nodes {
                ports.entry((&w.name_key, *n)).or_default().push(*id);
            }
        }
        let mut visited = HashSet::new();
        for id in &candidates {
            if visited.contains(id) {
                continue;
            }
            let mut group = BTreeSet::new();
            let mut pending = vec![*id];
            while let Some(id) = pending.pop() {
                if !visited.insert(id) {
                    continue;
                }
                group.insert(id);
                let w = &data.ways[&id];
                for n in &w.nodes {
                    pending.extend(&ports[&(w.name_key.as_str(), *n)]);
                }
            }
            if group.iter().any(|id| uncovered.contains(id)) {
                targets.insert(format!("W{}", group.first().unwrap()));
            }
        }
    }
    let available: HashSet<_> = r.available_way_ids.into_iter().collect();
    let mut candidates = vec![];
    for rid in targets {
        let (ids, parts) = graph::main_ids(&data, &rid, &order);
        if ids
            .iter()
            .any(|id| !data.ways.contains_key(id) && available.contains(id))
        {
            return Err("available canal way is missing from raw dataset".into());
        }
        if ids.is_empty()
            || ids
                .iter()
                .any(|id| main.contains(id) || !available.contains(id))
        {
            continue;
        }
        if ids.iter().any(|id| {
            let w = &data.ways[id];
            (!raw::tag(&w.tags, "wikidata").is_empty() && raw::tag(&w.tags, "wikidata") != rid)
                || r.memberships
                    .get(id)
                    .into_iter()
                    .flatten()
                    .map(|id| &data.relations[id])
                    .any(|rel| raw::tag(&rel.tags, "waterway") == "canal" && identity(rel) != rid)
        }) {
            continue;
        }
        let edges: BTreeSet<_> = ids
            .iter()
            .flat_map(|id| data.ways[id].nodes.windows(2))
            .map(|p| key(p[0], p[1]))
            .filter(|e| existing.contains(e))
            .collect();
        candidates
            .push(json!({"canal_id":rid,"way_ids":ids,"main_way_parts":parts,"edge_pairs":edges}));
    }
    Ok(json!({"schema_version":1,"candidates":candidates}))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Inspect {
    schema_version: u32,
    mode: String,
    way_ids: Vec<i64>,
    main_nodes: Vec<i64>,
    node_order: Vec<i64>,
    edges: Vec<Edge>,
}
fn inspect(r: Inspect) -> Result<Value, String> {
    if r.schema_version != 40 || r.mode != "inspect" {
        return Err("invalid canal inspection schema".into());
    }
    let ids: HashSet<_> = r.way_ids.into_iter().collect();
    let nodes: HashSet<_> = r.node_order.iter().copied().collect();
    if nodes.len() != r.node_order.len() {
        return Err("duplicate canal component node".into());
    }
    let mut degree: HashMap<i64, usize> = nodes.iter().map(|n| (*n, 0)).collect();
    let mut used = HashSet::new();
    let mut seen = HashSet::new();
    let mut neighbors: HashMap<i64, Vec<i64>> = HashMap::new();
    for e in r.edges {
        if e.a == e.b
            || !nodes.contains(&e.a)
            || !nodes.contains(&e.b)
            || !e.length_m.is_finite()
            || e.length_m < 0.
            || !seen.insert(key(e.a, e.b))
        {
            return Err("invalid canal component edge".into());
        }
        *degree.get_mut(&e.a).unwrap() += 1;
        *degree.get_mut(&e.b).unwrap() += 1;
        neighbors.entry(e.a).or_default().push(e.b);
        neighbors.entry(e.b).or_default().push(e.a);
        used.extend(e.way_ids.into_iter().filter(|id| ids.contains(id)));
    }
    let endpoints: Vec<_> = r
        .node_order
        .iter()
        .filter(|n| degree[n] == 1)
        .copied()
        .collect();
    let main: HashSet<_> = r.main_nodes.into_iter().collect();
    let contacts: HashSet<_> = nodes.intersection(&main).copied().collect();
    let mut connected = HashSet::new();
    let mut pending = r
        .node_order
        .first()
        .copied()
        .into_iter()
        .collect::<Vec<_>>();
    while let Some(n) = pending.pop() {
        if connected.insert(n) {
            pending.extend(neighbors.get(&n).into_iter().flatten());
        }
    }
    let eligible = !nodes.is_empty()
        && connected == nodes
        && seen.len() + 1 == nodes.len()
        && degree.values().all(|d| *d <= 2)
        && used == ids
        && endpoints.len() == 2
        && contacts == endpoints.iter().copied().collect();
    Ok(
        json!({"schema_version":1,"eligible":eligible,"endpoints":if eligible{endpoints}else{vec![]}}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Context {
    relation_id: i64,
    source_node_id: i64,
    mouth_node_id: i64,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Finish {
    schema_version: u32,
    mode: String,
    canal_id: String,
    way_ids: Vec<i64>,
    ways: Vec<raw::RawWay>,
    main_way_ids: Vec<i64>,
    main_path: Vec<i64>,
    context: Context,
    upstream_path: Vec<i64>,
    edges: Vec<Edge>,
}
fn finish(r: Finish) -> Result<Value, String> {
    if r.schema_version != 40 || r.mode != "finish" {
        return Err("invalid canal edit schema".into());
    }
    let ways: HashMap<_, _> = r.ways.into_iter().map(|w| (w.id, w)).collect();
    let main: HashSet<_> = r.main_way_ids.into_iter().collect();
    let stations: HashMap<_, _> = r
        .main_path
        .iter()
        .enumerate()
        .map(|(i, n)| (*n, i))
        .collect();
    let c = r.context;
    if !c
        .way_ids
        .iter()
        .filter(|id| ways.contains_key(id))
        .all(|id| main.contains(id))
        || stations
            .get(&c.source_node_id)
            .zip(stations.get(&c.mouth_node_id))
            .is_none_or(|(a, b)| a <= b)
    {
        return Ok(json!({"schema_version":1,"diagnostics":[],"edits":[],"downstream":[]}));
    }
    if r.upstream_path.first() != Some(&c.mouth_node_id) {
        return Err("invalid canal path start".into());
    }
    let downstream: Vec<_> = r.upstream_path.into_iter().rev().collect();
    let index: HashMap<_, _> = downstream
        .iter()
        .enumerate()
        .map(|(i, n)| (*n, i))
        .collect();
    if index.len() != downstream.len() {
        return Err("duplicate canal path node".into());
    }
    let ids: BTreeSet<_> = r.way_ids.into_iter().collect();
    let mut diagnostics = vec![];
    for id in &ids {
        if let Some(w) = ways.get(id) {
            let reversed: BTreeSet<_> = w
                .nodes
                .windows(2)
                .filter(|p| {
                    index
                        .get(&p[0])
                        .zip(index.get(&p[1]))
                        .is_some_and(|(a, b)| a > b)
                })
                .flat_map(|p| p.iter().copied())
                .collect();
            if !reversed.is_empty() {
                diagnostics.push(json!({"reason":"reversed_canal_way","way_id":id,"way_ids":[id],"node_ids":reversed,"canal_id":r.canal_id,"parent_relation_id":c.relation_id}));
            }
        }
    }
    let mut edits = vec![];
    if !diagnostics.is_empty() {
        let edges: HashMap<_, _> = r.edges.into_iter().map(|e| (key(e.a, e.b), e)).collect();
        for p in downstream.windows(2) {
            let e = edges
                .get(&key(p[0], p[1]))
                .ok_or("missing canal path edge")?;
            if !e.length_m.is_finite() || e.length_m < 0. {
                return Err("invalid canal edit metric".into());
            }
            let membership: BTreeSet<_> = e
                .way_ids
                .iter()
                .filter(|id| ids.contains(id))
                .copied()
                .collect();
            edits.push(json!({"a":p[0],"b":p[1],"way_ids":membership,"length_m":e.length_m}));
        }
    }
    Ok(json!({"schema_version":1,"diagnostics":diagnostics,"edits":edits,"downstream":downstream}))
}
pub fn run() -> Result<Value, String> {
    let v: Value = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    match v.get("mode").and_then(Value::as_str) {
        Some("prepare") => prepare(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("inspect") => inspect(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("finish") => finish(serde_json::from_value(v).map_err(|e| e.to_string())?),
        _ => Err("unknown canal orientation mode".into()),
    }
}
