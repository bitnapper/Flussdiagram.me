//! Stable side-network ports, representative path and alternate segments.
use crate::side_paths::Edge;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Path {
    pub(crate) nodes: Vec<i64>,
    pub(crate) outlet: i64,
    pub(crate) inlet: i64,
    pub(crate) length_m: f64,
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
/// Immutable lookup tables borrowed from one already-oriented side graph.
/// Preparation is lazy in the retained caller: unpublished groups need no routes.
pub(crate) struct Prepared<'a> {
    edges: HashMap<(i64, i64), &'a Edge>,
    station: HashMap<i64, i64>,
    distances: HashMap<i64, f64>,
}
pub(crate) struct Query {
    pub(crate) paths: Vec<Path>,
    pub(crate) alternatives: Vec<Vec<i64>>,
    pub(crate) outlet_order: Vec<i64>,
    pub(crate) inlet_order: Vec<i64>,
}
impl<'a> Prepared<'a> {
    fn new(
        source_edges: &'a [Edge],
        main_index: Vec<Index>,
        source_distances: Vec<Distance>,
    ) -> Result<Self, String> {
        let mut edges = HashMap::new();
        for e in source_edges {
            if !e.length_m.is_finite()
                || e.length_m < 0.0
                || e.way_ids.is_empty()
                || edges.insert((e.a, e.b), e).is_some()
            {
                return Err("invalid side route edge".into());
            }
        }
        let mut station = HashMap::new();
        for i in main_index {
            if station.insert(i.node, i.index).is_some() {
                return Err("duplicate main index".into());
            }
        }
        let mut distances = HashMap::new();
        for d in source_distances {
            if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
                return Err("invalid main distance".into());
            }
        }

        Ok(Self {
            edges,
            station,
            distances,
        })
    }
    pub(crate) fn retained(
        source_edges: &'a [Edge],
        main: &[i64],
        distances: &[Value],
    ) -> Result<Self, String> {
        if main.len() != distances.len() {
            return Err("side route main path/distance length mismatch".into());
        }
        let index = main
            .iter()
            .enumerate()
            .map(|(index, node)| {
                Ok(Index {
                    node: *node,
                    index: i64::try_from(index).map_err(|e| e.to_string())?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        let distances = main
            .iter()
            .zip(distances)
            .map(|(node, value)| {
                Ok(Distance {
                    node: *node,
                    distance_m: value.as_f64().ok_or("invalid main distance")?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?;
        Self::new(source_edges, index, distances)
    }
    pub(crate) fn run(&self, query: Query) -> Result<Value, String> {
        build_with(query, self)
    }
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 29 || r.paths.is_empty() {
        return Err("invalid side routes schema or empty paths".into());
    }
    let prepared = Prepared::new(&r.edges, r.main_index, r.distances)?;
    prepared.run(Query {
        paths: r.paths,
        alternatives: r.alternatives,
        outlet_order: r.outlet_order,
        inlet_order: r.inlet_order,
    })
}
fn build_with(r: Query, prepared: &Prepared<'_>) -> Result<Value, String> {
    if r.paths.is_empty() {
        return Err("invalid side routes schema or empty paths".into());
    }
    let Prepared {
        edges,
        station,
        distances,
    } = prepared;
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
    let r = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_queries_are_independent_and_borrow_edges() {
        let edges = vec![Edge {
            a: 1,
            b: 2,
            length_m: 10.,
            way_ids: vec![7],
        }];
        let prepared = Prepared::retained(&edges, &[1, 2], &[json!(20.), json!(0.)]).unwrap();
        assert!(std::ptr::eq(prepared.edges[&(1, 2)], &edges[0]));
        let query = || Query {
            paths: vec![Path {
                nodes: vec![1, 2],
                outlet: 1,
                inlet: 2,
                length_m: 10.,
            }],
            alternatives: vec![],
            outlet_order: vec![1],
            inlet_order: vec![2],
        };
        let first = prepared.run(query()).unwrap();
        let mut invalid = query();
        invalid.paths[0].nodes = vec![1, 3];
        assert!(prepared.run(invalid).is_err());
        assert_eq!(prepared.run(query()).unwrap(), first);
    }
    #[test]
    fn retained_preparation_validates_typed_inputs() {
        assert!(Prepared::retained(&[], &[1], &[]).is_err());
        assert!(Prepared::retained(&[], &[1], &[Value::Null]).is_err());
        assert!(Prepared::retained(&[], &[1, 1], &[json!(0.), json!(1.)]).is_err());
        for length_m in [-1., f64::NAN, f64::INFINITY] {
            let edges = vec![Edge {
                a: 1,
                b: 2,
                length_m,
                way_ids: vec![7],
            }];
            assert!(Prepared::retained(&edges, &[], &[]).is_err());
        }
        let duplicate = vec![
            Edge {
                a: 1,
                b: 2,
                length_m: 1.,
                way_ids: vec![7],
            },
            Edge {
                a: 1,
                b: 2,
                length_m: 1.,
                way_ids: vec![8],
            },
        ];
        assert!(Prepared::retained(&duplicate, &[], &[]).is_err());
    }
    #[test]
    fn representative_length_tie_keeps_first() {
        let r=serde_json::from_value(json!({"schema_version":29,"paths":[{"nodes":[1,9,2],"outlet":1,"inlet":2,"length_m":2.},{"nodes":[1,8,2],"outlet":1,"inlet":2,"length_m":2.}],"alternatives":[],"edges":[{"a":1,"b":9,"length_m":1.,"way_ids":[10]},{"a":9,"b":2,"length_m":1.,"way_ids":[10]},{"a":1,"b":8,"length_m":1.,"way_ids":[10]},{"a":8,"b":2,"length_m":1.,"way_ids":[10]}],"main_index":[{"node":1,"index":1},{"node":2,"index":0}],"distances":[{"node":1,"distance_m":1000.},{"node":2,"distance_m":0.}],"outlet_order":[1],"inlet_order":[2]})).unwrap();
        assert_eq!(build(r).unwrap()["representative_index"], 0);
    }
}
