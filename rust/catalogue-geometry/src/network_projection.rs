//! Relation membership and nearest-segment projection for network point features.
use crate::path_events::{validate_specs, Spec};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};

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
    let request = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid network projection request: {e}"))?;
    build(request)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RetainedOptions {
    main_way_ids: Vec<i64>,
    assigned_node_ids: Vec<i64>,
    segments: Vec<Segment>,
    feature_specs: Vec<Spec>,
    network_feature_specs: Vec<Spec>,
}

/// Keep the schema-13 algorithm and validation, but avoid whole-dataset JSON
/// trees when the model already holds an imported native dataset.
pub(crate) fn retained(data: &crate::pbf::Imported, options: Value) -> Result<Value, String> {
    let options: RetainedOptions = serde_json::from_value(options).map_err(|e| e.to_string())?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    build(Request {
        schema_version: 13,
        nodes: order
            .nodes
            .iter()
            .map(|id| {
                let n = &data.nodes[id];
                Node {
                    id: *id,
                    lon: n.lon,
                    lat: n.lat,
                    tags: data
                        .node_tags
                        .get(id)
                        .into_iter()
                        .flatten()
                        .map(|(k, v)| (k.clone(), v.clone()))
                        .collect(),
                }
            })
            .collect(),
        ways: order
            .ways
            .iter()
            .map(|id| Way {
                id: *id,
                nodes: data.ways[id].nodes.clone(),
            })
            .collect(),
        relations: order
            .relations
            .iter()
            .map(|id| {
                let r = &data.relations[id];
                Relation {
                    id: *id,
                    way_ids: r
                        .members
                        .iter()
                        .filter(|m| m.kind == "way")
                        .filter_map(|m| m.r#ref)
                        .collect(),
                    node_ids: r
                        .members
                        .iter()
                        .filter(|m| m.kind == "node")
                        .filter_map(|m| m.r#ref)
                        .collect(),
                }
            })
            .collect(),
        main_way_ids: options.main_way_ids,
        assigned_node_ids: options.assigned_node_ids,
        segments: options.segments,
        feature_specs: options.feature_specs,
        network_feature_specs: options.network_feature_specs,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_matches_json_membership_order_and_validation() {
        let spec =
            json!([{"kind":"weir","tags":[["waterway","weir"]],"present_tags":[],"variants":[]}]);
        let packet = json!({"schema_version":13,
            "nodes":[{"id":1,"lon":0.,"lat":0.,"tags":{}},
                     {"id":2,"lon":1.,"lat":0.,"tags":{}},
                     {"id":3,"lon":0.5,"lat":0.1,"tags":{"waterway":"weir","name":"Wehr"}}],
            "ways":[{"id":10,"nodes":[1,2]},{"id":11,"nodes":[3,99]}],
            "relations":[{"id":20,"way_ids":[10,999],"node_ids":[3,3,99]},
                         {"id":21,"way_ids":[10,11,11],"node_ids":[]}],
            "main_way_ids":[10],"assigned_node_ids":[],
            "segments":[{"nodes":[1,2],"length_m":100.,"start_distance_m":0.}],
            "feature_specs":spec,"network_feature_specs":spec});
        let source: Request = serde_json::from_value(packet.clone()).unwrap();
        let mut data = crate::pbf::Imported {
            nodes: source
                .nodes
                .iter()
                .map(|n| {
                    (
                        n.id,
                        crate::Node {
                            id: n.id,
                            lon: n.lon,
                            lat: n.lat,
                        },
                    )
                })
                .collect(),
            node_tags: source
                .nodes
                .iter()
                .filter(|n| !n.tags.is_empty())
                .map(|n| {
                    (
                        n.id,
                        n.tags.iter().map(|(k, v)| (k.clone(), v.clone())).collect(),
                    )
                })
                .collect(),
            ways: source
                .ways
                .iter()
                .map(|w| {
                    (
                        w.id,
                        crate::raw::RawWay {
                            id: w.id,
                            nodes: w.nodes.clone(),
                            tags: Default::default(),
                            name_key: String::new(),
                        },
                    )
                })
                .collect(),
            relations: source
                .relations
                .iter()
                .map(|r| {
                    (
                        r.id,
                        crate::raw::Relation {
                            id: r.id,
                            tags: Default::default(),
                            members: r
                                .way_ids
                                .iter()
                                .map(|id| crate::raw::Member {
                                    kind: "way".into(),
                                    r#ref: Some(*id),
                                    role: None,
                                })
                                .chain(r.node_ids.iter().map(|id| crate::raw::Member {
                                    kind: "node".into(),
                                    r#ref: Some(*id),
                                    role: None,
                                }))
                                .collect(),
                        },
                    )
                })
                .collect(),
            tag_orders: None,
            order: Some(crate::pbf::DatasetOrder {
                nodes: vec![1, 2, 3],
                ways: vec![10, 11],
                relations: vec![20, 21],
            }),
        };
        for change in [
            "normal",
            "assigned",
            "duplicate_main",
            "missing_endpoint",
            "no_segments",
            "invalid_rule",
        ] {
            let mut full = packet.clone();
            match change {
                "assigned" => full["assigned_node_ids"] = json!([3]),
                "duplicate_main" => full["main_way_ids"] = json!([10, 10]),
                "missing_endpoint" => full["segments"][0]["nodes"] = json!([1, 99]),
                "no_segments" => full["segments"] = json!([]),
                "invalid_rule" => full["feature_specs"][0]["kind"] = json!(""),
                _ => (),
            }
            let expected = build(serde_json::from_value(full.clone()).unwrap());
            for key in ["schema_version", "nodes", "ways", "relations"] {
                full.as_object_mut().unwrap().remove(key);
            }
            assert_eq!(retained(&data, full), expected, "{change}");
        }
        let mut options = packet.clone();
        for key in ["schema_version", "nodes", "ways", "relations"] {
            options.as_object_mut().unwrap().remove(key);
        }
        let first = retained(&data, options.clone()).unwrap();
        assert_eq!(
            first["events"][0]["match_method"],
            "relation_node_projection"
        );
        data.order.as_mut().unwrap().relations.reverse();
        let reversed = retained(&data, options.clone()).unwrap();
        assert_eq!(
            reversed["events"][0]["match_method"],
            "network_node_projection"
        );
        data.order.as_mut().unwrap().nodes.push(1);
        assert_eq!(
            retained(&data, options).unwrap_err(),
            "invalid or duplicate projection node"
        );
    }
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
