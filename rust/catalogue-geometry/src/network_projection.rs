//! Relation membership and nearest-segment projection for network point features.
use crate::path_events::{validate_specs, Spec};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{self, BufReader};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    way_ids: Vec<i64>,
    node_ids: Vec<i64>,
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
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    main_way_ids: Vec<i64>,
    assigned_node_ids: Vec<i64>,
    segments: Vec<Segment>,
    feature_specs: Vec<Spec>,
    network_feature_specs: Vec<Spec>,
}
// CPython evaluates float ** 2 with a runtime libm pow call. Prevent LLVM
// replacing a constant exponent with multiplication, which can round differently.
pub(crate) fn square(value: f64) -> f64 {
    value.powf(std::hint::black_box(2.0))
}
fn projection(node: &Node, a: &Node, b: &Node) -> Result<(f64, f64), String> {
    let latitude = ((a.lat + b.lat + node.lat) / 3.).to_radians();
    let scale = latitude.cos();
    let (ax, ay) = (a.lon * scale, a.lat);
    let (bx, by) = (b.lon * scale, b.lat);
    let (px, py) = (node.lon * scale, node.lat);
    let (dx, dy) = (bx - ax, by - ay);
    let length_squared = dx * dx + dy * dy;
    let fraction = if length_squared == 0. {
        0.
    } else {
        (((px - ax) * dx + (py - ay) * dy) / length_squared).clamp(0., 1.)
    };
    let projected_x = ax + fraction * dx;
    let projected_y = ay + fraction * dy;
    let offset_squared = square(px - projected_x) + square(py - projected_y);
    if !fraction.is_finite() || !offset_squared.is_finite() {
        return Err("non-finite network projection".into());
    }
    Ok((offset_squared, fraction))
}
fn unique(ids: &[i64]) -> Result<HashSet<i64>, String> {
    let set: HashSet<_> = ids.iter().copied().collect();
    if set.len() != ids.len() {
        return Err("duplicate IDs".into());
    }
    Ok(set)
}
fn build(request: Request) -> Result<Value, String> {
    if request.schema_version != 13 {
        return Err("unsupported network projection schema_version".into());
    }
    validate_specs(&request.feature_specs)?;
    validate_specs(&request.network_feature_specs)?;
    let main = unique(&request.main_way_ids)?;
    let mut seen = unique(&request.assigned_node_ids)?;
    let mut nodes = HashMap::new();
    for node in request.nodes {
        if !node.lon.is_finite() || !node.lat.is_finite() || nodes.insert(node.id, node).is_some() {
            return Err("invalid or duplicate projection node".into());
        }
    }
    let mut ways = HashMap::new();
    for way in request.ways {
        if ways.insert(way.id, way.nodes).is_some() {
            return Err("duplicate projection way".into());
        }
    }
    let mut relation_ids = HashSet::new();
    for relation in &request.relations {
        if !relation_ids.insert(relation.id) {
            return Err("duplicate projection relation".into());
        }
    }
    let mut segment_ids = HashSet::new();
    for segment in &request.segments {
        let [a, b] = segment.nodes;
        if a == b
            || !nodes.contains_key(&a)
            || !nodes.contains_key(&b)
            || !segment_ids.insert((a, b))
            || !segment.length_m.is_finite()
            || segment.length_m < 0.
            || !segment.start_distance_m.is_finite()
            || segment.start_distance_m < 0.
        {
            return Err("invalid projection segment".into());
        }
    }
    let mut events = Vec::new();
    if request.segments.is_empty() {
        return Ok(json!({"schema_version":1,"events":events}));
    }
    for relation in request.relations {
        if !relation.way_ids.iter().any(|id| main.contains(id)) {
            continue;
        }
        let way_nodes: HashSet<_> = relation
            .way_ids
            .iter()
            .filter_map(|id| ways.get(id))
            .flatten()
            .copied()
            .collect();
        let candidates: BTreeSet<_> = way_nodes.iter().copied().chain(relation.node_ids).collect();
        for id in candidates {
            if seen.contains(&id) {
                continue;
            }
            let Some(node) = nodes.get(&id) else { continue };
            if !request
                .network_feature_specs
                .iter()
                .any(|spec| spec.classify(&node.tags).is_some())
            {
                continue;
            }
            let kind = request
                .feature_specs
                .iter()
                .find_map(|spec| spec.classify(&node.tags))
                .ok_or("network feature without general classification")?;
            let mut best: Option<(f64, i64, i64, f64, usize)> = None;
            for (index, segment) in request.segments.iter().enumerate() {
                let [a, b] = segment.nodes;
                let (offset, fraction) = projection(node, &nodes[&a], &nodes[&b])?;
                let candidate = (offset, a, b, fraction, index);
                // The final index is only a lookup; the first four fields are
                // the exact reference tie key. Duplicate segments are rejected.
                if best.is_none_or(|previous| {
                    (offset, a, b, fraction) < (previous.0, previous.1, previous.2, previous.3)
                }) {
                    best = Some(candidate);
                }
            }
            let (offset, a, b, fraction, index) = best.unwrap();
            let segment = &request.segments[index];
            let km = (segment.start_distance_m + fraction * segment.length_m) / 1000.;
            if !km.is_finite() {
                return Err("non-finite projected kilometre".into());
            }
            events.push(json!({"node_id":id,"km":km,"kind":kind,
                "label":node.tags.get("name").map_or("",String::as_str),
                "match_method":if way_nodes.contains(&id) { "network_node_projection" } else { "relation_node_projection" },
                "segment_node_ids":[a,b],"fraction":fraction,"offset_squared":offset}));
            seen.insert(id);
        }
    }
    Ok(json!({"schema_version":1,"events":events}))
}
pub fn run() -> Result<Value, String> {
    let request = serde_json::from_reader(BufReader::new(io::stdin().lock()))
        .map_err(|e| format!("invalid network projection request: {e}"))?;
    build(request)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn square_uses_reference_runtime_power_rounding() {
        let x = std::hint::black_box(-0.19560765443721428);
        assert_eq!(square(x), 0.03826235447442864);
        assert_ne!(square(x), x * x);
    }
    #[test]
    fn collapsed_geometry_projects_to_segment_start() {
        let a = Node {
            id: 1,
            lon: 10.,
            lat: 51.,
            tags: HashMap::new(),
        };
        let p = Node {
            id: 3,
            lon: 10.1,
            lat: 51.1,
            tags: HashMap::new(),
        };
        assert_eq!(projection(&p, &a, &a).unwrap().1, 0.);
    }
}
