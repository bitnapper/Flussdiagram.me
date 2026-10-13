//! Stable side-network ports, representative path and alternate segments.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{self, BufReader};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Path {
    nodes: Vec<i64>,
    outlet: i64,
    inlet: i64,
    length_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edge {
    a: i64,
    b: i64,
    length_m: f64,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Index {
    node: i64,
    index: i64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Distance {
    node: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    paths: Vec<Path>,
    alternatives: Vec<Vec<i64>>,
    edges: Vec<Edge>,
    main_index: Vec<Index>,
    distances: Vec<Distance>,
    outlet_order: Vec<i64>,
    inlet_order: Vec<i64>,
}
#[derive(Serialize)]
struct Connection {
    node_id: i64,
    km: f64,
    role: &'static str,
}
#[derive(Serialize)]
struct Section {
    node_ids: Vec<i64>,
    way_ids: Vec<i64>,
    start_node_id: i64,
    end_node_id: i64,
    start_distance_km: f64,
    end_distance_km: f64,
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 29 || r.paths.is_empty() {
        return Err("invalid side routes schema or empty paths".into());
    }
    let mut edges = HashMap::new();
    for e in r.edges {
        if !e.length_m.is_finite()
            || e.length_m < 0.0
            || e.way_ids.is_empty()
            || edges.insert((e.a, e.b), e).is_some()
        {
            return Err("invalid side route edge".into());
        }
    }
    let mut station = HashMap::new();
    for i in r.main_index {
        if station.insert(i.node, i.index).is_some() {
            return Err("duplicate main index".into());
        }
    }
    let mut distances = HashMap::new();
    for d in r.distances {
        if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
            return Err("invalid main distance".into());
        }
    }
    for p in &r.paths {
        if p.nodes.len() < 2
            || !p.length_m.is_finite()
            || p.length_m < 0.0
            || p.nodes
                .windows(2)
                .any(|w| !edges.contains_key(&(w[0], w[1])))
        {
            return Err("invalid primary route".into());
        }
    }
    for p in &r.alternatives {
        if p.windows(2).any(|w| !edges.contains_key(&(w[0], w[1]))) {
            return Err("invalid alternative route".into());
        }
    }
    let mut connections = vec![];
    for (role, mut nodes, expected) in [
        (
            "outlet",
            r.outlet_order,
            r.paths.iter().map(|p| p.outlet).collect::<HashSet<_>>(),
        ),
        (
            "inlet",
            r.inlet_order,
            r.paths.iter().map(|p| p.inlet).collect::<HashSet<_>>(),
        ),
    ] {
        if nodes.len() != expected.len()
            || nodes.iter().copied().collect::<HashSet<_>>() != expected
            || nodes
                .iter()
                .any(|n| !station.contains_key(n) || !distances.contains_key(n))
        {
            return Err("invalid port order evidence".into());
        }
        nodes.sort_by_key(|n| station[n]);
        for node_id in nodes {
            connections.push(Connection {
                node_id,
                km: distances[&node_id] / 1000.,
                role,
            });
        }
    }
    connections.sort_by(|a, b| {
        a.km.partial_cmp(&b.km)
            .unwrap()
            .then_with(|| a.role.cmp(b.role))
    });
    let junction = connections[0].node_id;
    let rejoin = connections.last().unwrap().node_id;
    let mut representative = 0;
    for i in 1..r.paths.len() {
        if r.paths[i].length_m > r.paths[representative].length_m {
            representative = i;
        }
    }
    let side_path = r
        .paths
        .iter()
        .position(|p| p.nodes.contains(&junction))
        .unwrap_or(representative);
    let route = &r.paths[representative].nodes;
    let mut walked = HashMap::from([(route[0], 0.0)]);
    for w in route.windows(2) {
        let next = walked[&w[0]] + edges[&(w[0], w[1])].length_m;
        if !next.is_finite() {
            return Err("nonfinite side distance".into());
        }
        walked.insert(w[1], next);
    }
    let mut sections = vec![];
    let mut seen = HashSet::new();
    for nodes in &r.alternatives {
        let different: Vec<_> = nodes
            .iter()
            .enumerate()
            .filter(|(_, n)| !walked.contains_key(n))
            .map(|(i, _)| i)
            .collect();
        let (Some(&first), Some(&last)) = (different.first(), different.last()) else {
            continue;
        };
        if first == 0 || last == nodes.len() - 1 {
            continue;
        }
        let start = nodes[first - 1];
        let end = nodes[last + 1];
        let (Some(&low), Some(&high)) = (walked.get(&start), walked.get(&end)) else {
            continue;
        };
        if low >= high {
            continue;
        }
        let a = nodes.iter().position(|n| *n == start).unwrap();
        let b = nodes.iter().position(|n| *n == end).unwrap();
        let segment = if a <= b {
            nodes[a..=b].to_vec()
        } else {
            vec![]
        };
        let a = route.iter().position(|n| *n == start).unwrap();
        let b = route.iter().position(|n| *n == end).unwrap();
        let primary = if a <= b {
            route[a..=b].to_vec()
        } else {
            vec![]
        };
        if segment == primary {
            continue;
        }
        let mut ids = BTreeSet::new();
        for w in segment.windows(2) {
            ids.extend(edges[&(w[0], w[1])].way_ids.iter().copied());
        }
        let way_ids: Vec<_> = ids.into_iter().collect();
        if !seen.insert((start, end, way_ids.clone())) {
            continue;
        }
        sections.push(Section {
            node_ids: segment,
            way_ids,
            start_node_id: start,
            end_node_id: end,
            start_distance_km: low / 1000.,
            end_distance_km: high / 1000.,
        });
    }
    Ok(
        json!({"schema_version":1,"connections":connections,"junction":junction,"rejoin":rejoin,"representative_index":representative,"side_path_index":side_path,"side_paths":sections}),
    )
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn representative_length_tie_keeps_first() {
        let r=serde_json::from_value(json!({"schema_version":29,"paths":[{"nodes":[1,9,2],"outlet":1,"inlet":2,"length_m":2.},{"nodes":[1,8,2],"outlet":1,"inlet":2,"length_m":2.}],"alternatives":[],"edges":[{"a":1,"b":9,"length_m":1.,"way_ids":[10]},{"a":9,"b":2,"length_m":1.,"way_ids":[10]},{"a":1,"b":8,"length_m":1.,"way_ids":[10]},{"a":8,"b":2,"length_m":1.,"way_ids":[10]}],"main_index":[{"node":1,"index":1},{"node":2,"index":0}],"distances":[{"node":1,"distance_m":1000.},{"node":2,"distance_m":0.}],"outlet_order":[1],"inlet_order":[2]})).unwrap();
        assert_eq!(build(r).unwrap()["representative_index"], 0);
    }
}
