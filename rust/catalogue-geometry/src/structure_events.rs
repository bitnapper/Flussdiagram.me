//! Collapse linear and relation-mapped water-control structures to stem events.
use crate::crossings::intersection;
use crate::network_projection::square;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    way_ids: Vec<i64>,
    node_ids: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Position {
    id: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Segment {
    nodes: [i64; 2],
    length_m: f64,
    start_distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct NodeEvent {
    id: i64,
    kind: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Passage {
    object_type: String,
    osm_id: i64,
    downstream_node_id: i64,
    upstream_node_id: i64,
    downstream_km: f64,
    upstream_km: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    path: Vec<Position>,
    segments: Vec<Segment>,
    node_events: Vec<NodeEvent>,
    passages: Vec<Passage>,
    way_rules: Vec<[String; 3]>,
    relation_rules: Vec<[String; 3]>,
    relations_only: bool,
}
#[derive(Serialize)]
struct Event {
    osm_id: i64,
    object_type: String,
    km: f64,
    kind: String,
    label: String,
    match_method: String,
    matched_node_ids: Vec<i64>,
    matched_km_range: [f64; 2],
    boundary_object_type: Option<String>,
    boundary_osm_id: Option<i64>,
}
struct BoundaryMatch {
    key: (f64, f64, String, i64),
    passage_index: usize,
    km: f64,
    nodes: Vec<i64>,
}
fn classify<'a>(tags: &HashMap<String, String>, rules: &'a [[String; 3]]) -> Option<&'a str> {
    rules
        .iter()
        .find(|r| tags.get(&r[0]) == Some(&r[1]))
        .map(|r| r[2].as_str())
}
fn hits(ids: impl Iterator<Item = i64>, index: &HashMap<i64, usize>) -> Vec<i64> {
    let set: HashSet<_> = ids.filter(|id| index.contains_key(id)).collect();
    let mut ids: Vec<_> = set.into_iter().collect();
    ids.sort_by_key(|id| index[id]);
    ids
}
fn distance(a: &Node, b: &Node) -> f64 {
    let scale = ((a.lat + b.lat) / 2.).to_radians().cos();
    square((a.lon - b.lon) * scale) + square(a.lat - b.lat)
}
fn shared_event(
    id: i64,
    object_type: &str,
    kind: &str,
    label: &str,
    matched: Vec<i64>,
    values: Vec<f64>,
) -> Result<Event, String> {
    let lower = values
        .iter()
        .copied()
        .reduce(f64::min)
        .ok_or("empty event range")?;
    let upper = values.iter().copied().reduce(f64::max).unwrap();
    let km = (lower + upper) / 2.;
    if !km.is_finite() {
        return Err("non-finite structure kilometre".into());
    }
    Ok(Event {
        osm_id: id,
        object_type: object_type.into(),
        km,
        kind: kind.into(),
        label: label.into(),
        match_method: if matched.is_empty() {
            "geometric_intersection"
        } else {
            "shared_main_nodes"
        }
        .into(),
        matched_node_ids: matched,
        matched_km_range: [lower, upper],
        boundary_object_type: None,
        boundary_osm_id: None,
    })
}
fn build(r: Request, retained: bool) -> Result<Value, String> {
    if r.schema_version != 15 {
        return Err("unsupported structure events schema_version".into());
    }
    for rule in r.way_rules.iter().chain(&r.relation_rules) {
        if rule[0].is_empty() || !["dam", "weir"].contains(&rule[2].as_str()) {
            return Err("invalid structure rule".into());
        }
    }
    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid or duplicate structure node".into());
        }
    }
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.id, w).is_some() {
            return Err("duplicate structure way".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in &r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate structure relation".into());
        }
    }
    let mut index = HashMap::new();
    let mut distances = HashMap::new();
    for (i, p) in r.path.iter().enumerate() {
        if !p.distance_m.is_finite()
            || distances.get(&p.id).is_some_and(|old| *old != p.distance_m)
            || (!retained && index.contains_key(&p.id))
        {
            return Err("invalid structure path position".into());
        }
        index.insert(p.id, i);
        distances.insert(p.id, p.distance_m);
    }
    let mut node_events = HashMap::new();
    for e in r.node_events {
        if node_events.insert(e.id, e.kind).is_some() {
            return Err("duplicate node event".into());
        }
    }
    let retained_pairs: HashSet<_> = if retained {
        r.path.windows(2).map(|p| [p[0].id, p[1].id]).collect()
    } else {
        HashSet::new()
    };
    for s in &r.segments {
        if s.nodes.iter().any(|id| !nodes.contains_key(id))
            || !s.length_m.is_finite()
            || s.length_m < 0.
            || !s.start_distance_m.is_finite()
            || distances.get(&s.nodes[0]) != Some(&s.start_distance_m)
            || !index.contains_key(&s.nodes[1])
            || if retained {
                !retained_pairs.contains(&s.nodes)
            } else {
                index[&s.nodes[0]] + 1 != index[&s.nodes[1]]
            }
        {
            return Err("invalid structure segment".into());
        }
    }
    for p in &r.passages {
        if !["way", "relation"].contains(&p.object_type.as_str())
            || !p.downstream_km.is_finite()
            || !p.upstream_km.is_finite()
            || p.downstream_km > p.upstream_km
            || !nodes.contains_key(&p.downstream_node_id)
            || !nodes.contains_key(&p.upstream_node_id)
        {
            return Err("invalid structure passage".into());
        }
    }
    let suppressed = |matched: &[i64], kind: &str| {
        matched
            .iter()
            .any(|id| node_events.get(id).is_some_and(|v| v == kind))
    };
    let mut projected = Vec::new();
    if !r.relations_only {
        for w in &r.ways {
            let Some(kind) = classify(&w.tags, &r.way_rules) else {
                continue;
            };
            let matched = hits(w.nodes.iter().copied(), &index);
            let label = w.tags.get("name").map_or("", String::as_str);
            if !matched.is_empty() {
                if suppressed(&matched, kind) {
                    continue;
                }
                let values = matched.iter().map(|id| distances[id] / 1000.).collect();
                projected.push(shared_event(w.id, "way", kind, label, matched, values)?);
                continue;
            }
            if kind != "dam" {
                continue;
            }
            let mut best: Option<BoundaryMatch> = None;
            for (i, p) in r.passages.iter().enumerate() {
                // A receiving lake's shoreline alone cannot attach its remote dam.
                if r.path.first().is_some_and(|n| n.id == p.downstream_node_id) {
                    continue;
                }
                let boundary_ids: Vec<_> = if p.object_type == "way" {
                    vec![p.osm_id]
                } else {
                    relations
                        .get(&p.osm_id)
                        .map_or_else(Vec::new, |rel| rel.way_ids.clone())
                };
                let boundary_nodes: HashSet<_> = boundary_ids
                    .iter()
                    .filter_map(|id| ways.get(id))
                    .flat_map(|w| w.nodes.iter())
                    .copied()
                    .collect();
                let mut shared: Vec<_> = w
                    .nodes
                    .iter()
                    .copied()
                    .filter(|id| boundary_nodes.contains(id))
                    .collect();
                shared.sort_unstable();
                shared.dedup();
                if shared.is_empty() {
                    continue;
                }
                let mut downstream: Option<f64> = None;
                let mut upstream: Option<f64> = None;
                for id in &shared {
                    let n = nodes.get(id).ok_or("missing shared boundary node")?;
                    let d = distance(n, &nodes[&p.downstream_node_id]);
                    let u = distance(n, &nodes[&p.upstream_node_id]);
                    if !d.is_finite() || !u.is_finite() {
                        return Err("non-finite boundary distance".into());
                    }
                    downstream = Some(downstream.map_or(d, |old| old.min(d)));
                    upstream = Some(upstream.map_or(u, |old| old.min(u)));
                }
                let (d, u) = (downstream.unwrap(), upstream.unwrap());
                let (offset, km) = if d <= u {
                    (d, p.downstream_km)
                } else {
                    (u, p.upstream_km)
                };
                let candidate = BoundaryMatch {
                    key: (
                        offset,
                        p.upstream_km - p.downstream_km,
                        p.object_type.clone(),
                        p.osm_id,
                    ),
                    passage_index: i,
                    km,
                    nodes: shared,
                };
                if best.as_ref().is_none_or(|old| candidate.key < old.key) {
                    best = Some(candidate);
                }
            }
            if let Some(best) = best {
                let p = &r.passages[best.passage_index];
                let km = best.km;
                let matched_node_ids = best.nodes;
                projected.push(Event {
                    osm_id: w.id,
                    object_type: "way".into(),
                    km,
                    kind: kind.into(),
                    label: label.into(),
                    match_method: "waterbody_boundary".into(),
                    matched_node_ids,
                    matched_km_range: [km, km],
                    boundary_object_type: Some(p.object_type.clone()),
                    boundary_osm_id: Some(p.osm_id),
                });
            }
        }
    }
    let mut relation_events = Vec::new();
    let mut represented = HashSet::new();
    for rel in &r.relations {
        let Some(kind) = classify(&rel.tags, &r.relation_rules) else {
            continue;
        };
        let member_ways: Vec<_> = rel.way_ids.iter().filter_map(|id| ways.get(id)).collect();
        let matched = hits(
            member_ways
                .iter()
                .flat_map(|w| w.nodes.iter())
                .copied()
                .chain(rel.node_ids.iter().copied()),
            &index,
        );
        if suppressed(&matched, kind) {
            continue;
        }
        let mut values: Vec<_> = matched.iter().map(|id| distances[id] / 1000.).collect();
        for w in member_ways {
            for pair in w.nodes.windows(2) {
                let (Some(c), Some(d)) = (nodes.get(&pair[0]), nodes.get(&pair[1])) else {
                    continue;
                };
                for s in &r.segments {
                    let [aid, bid] = s.nodes;
                    let (a, b) = (&nodes[&aid], &nodes[&bid]);
                    if a.lon.max(b.lon) < c.lon.min(d.lon)
                        || a.lon.min(b.lon) > c.lon.max(d.lon)
                        || a.lat.max(b.lat) < c.lat.min(d.lat)
                        || a.lat.min(b.lat) > c.lat.max(d.lat)
                        || pair.contains(&aid)
                        || pair.contains(&bid)
                    {
                        continue;
                    }
                    if let Some(t) = intersection(
                        (a.lon, a.lat),
                        (b.lon, b.lat),
                        (c.lon, c.lat),
                        (d.lon, d.lat),
                    ) {
                        let km = (s.start_distance_m + t * s.length_m) / 1000.;
                        if !km.is_finite() {
                            return Err("non-finite relation kilometre".into());
                        }
                        values.push(km);
                    }
                }
            }
        }
        if values.is_empty() {
            continue;
        }
        relation_events.push(shared_event(
            rel.id,
            "relation",
            kind,
            rel.tags.get("name").map_or("", String::as_str),
            matched,
            values,
        )?);
        represented.extend(rel.way_ids.iter().copied());
    }
    projected.retain(|event| !represented.contains(&event.osm_id));
    projected.extend(relation_events);
    Ok(json!({"schema_version":1,"events":projected}))
}
pub fn run() -> Result<Value, String> {
    let mut value: Value = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    crate::proj_geod::prepare_segments(&mut value, 38, 15)?;
    build(
        serde_json::from_value(value).map_err(|e| e.to_string())?,
        false,
    )
}

/// Trusted retained routes may revisit a node. Python indexes the last occurrence;
/// segments still follow the original route, including every repeated visit.
pub(crate) fn retained(mut value: Value) -> Result<Value, String> {
    crate::proj_geod::prepare_segments(&mut value, 38, 15)?;
    build(
        serde_json::from_value(value).map_err(|e| e.to_string())?,
        true,
    )
}
