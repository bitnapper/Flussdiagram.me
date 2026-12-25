//! Relation membership and nearest-segment projection for network point features.
use crate::path_events::{validate_specs, Spec};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
    tags: crate::raw::Tags,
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
pub(crate) struct Segment {
    pub(crate) nodes: [i64; 2],
    pub(crate) length_m: f64,
    pub(crate) start_distance_m: f64,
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
fn projection(
    [lon, lat]: [f64; 2],
    [a_lon, a_lat]: [f64; 2],
    [b_lon, b_lat]: [f64; 2],
) -> Result<(f64, f64), String> {
    let latitude = ((a_lat + b_lat + lat) / 3.).to_radians();
    let scale = latitude.cos();
    let (ax, ay) = (a_lon * scale, a_lat);
    let (bx, by) = (b_lon * scale, b_lat);
    let (px, py) = (lon * scale, lat);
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
    let seen = unique(&request.assigned_node_ids)?;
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
    project(
        main,
        seen,
        &request.segments,
        &request.feature_specs,
        &request.network_feature_specs,
        request.relations.into_iter(),
        |id| nodes.get(&id).map(|n| [n.lon, n.lat]),
        |id| nodes.get(&id).map(|n| &n.tags),
        |id| ways.get(&id).map(Vec::as_slice),
    )
}

#[allow(clippy::too_many_arguments)]
fn project<'a>(
    main: HashSet<i64>,
    mut seen: HashSet<i64>,
    segments: &[Segment],
    specs: &[Spec],
    network_specs: &[Spec],
    relations: impl Iterator<Item = Relation>,
    point: impl Fn(i64) -> Option<[f64; 2]>,
    tags: impl Fn(i64) -> Option<&'a crate::raw::Tags>,
    way: impl Fn(i64) -> Option<&'a [i64]>,
) -> Result<Value, String> {
    let mut segment_ids = HashSet::new();
    let mut endpoints = Vec::with_capacity(segments.len());
    for segment in segments {
        let [a, b] = segment.nodes;
        let (Some(start), Some(end)) = (point(a), point(b)) else {
            return Err("invalid projection segment".into());
        };
        if a == b
            || !segment_ids.insert((a, b))
            || !segment.length_m.is_finite()
            || segment.length_m < 0.
            || !segment.start_distance_m.is_finite()
            || segment.start_distance_m < 0.
        {
            return Err("invalid projection segment".into());
        }
        endpoints.push((start, end));
    }
    drop(segment_ids);
    let mut events = Vec::new();
    if segments.is_empty() {
        return Ok(json!({"schema_version":1,"events":events}));
    }
    // Empty rules can match untagged nodes. Otherwise retain only tagged
    // candidates, in ascending ID order with way membership taking precedence.
    let empty = crate::raw::Tags::new();
    let accept_empty = network_specs
        .iter()
        .any(|s| s.classify_by(|_| None).is_some());
    for relation in relations {
        if !relation.way_ids.iter().any(|id| main.contains(id)) {
            continue;
        }
        let mut candidates = BTreeMap::new();
        for (id, on_way) in relation.node_ids.into_iter().map(|id| (id, false)).chain(
            relation
                .way_ids
                .into_iter()
                .filter_map(&way)
                .flatten()
                .map(|&id| (id, true)),
        ) {
            if !seen.contains(&id) && (accept_empty || tags(id).is_some_and(|t| !t.is_empty())) {
                candidates.insert(id, on_way);
            }
        }
        for (id, on_way) in candidates {
            let Some(node) = point(id) else { continue };
            let node_tags = tags(id).unwrap_or(&empty);
            if !network_specs.iter().any(|spec| {
                spec.classify_by(|k| node_tags.get(k).map(|v| v.as_str()))
                    .is_some()
            }) {
                continue;
            }
            let kind = specs
                .iter()
                .find_map(|spec| spec.classify_by(|k| node_tags.get(k).map(|v| v.as_str())))
                .ok_or("network feature without general classification")?;
            let mut best: Option<(f64, i64, i64, f64, usize)> = None;
            for (index, segment) in segments.iter().enumerate() {
                let [a, b] = segment.nodes;
                let (offset, fraction) = projection(node, endpoints[index].0, endpoints[index].1)?;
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
            let segment = &segments[index];
            let km = (segment.start_distance_m + fraction * segment.length_m) / 1000.;
            if !km.is_finite() {
                return Err("non-finite projected kilometre".into());
            }
            events.push(json!({"node_id":id,"km":km,"kind":kind,
                "label":node_tags.get("name").map_or("",|v| v.as_str()),
                "match_method":if on_way { "network_node_projection" } else { "relation_node_projection" },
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

fn distinct(ids: &[i64]) -> bool {
    if ids.windows(2).all(|pair| pair[0] < pair[1]) {
        return true;
    }
    let mut sorted = ids.to_vec();
    sorted.sort_unstable();
    sorted.windows(2).all(|pair| pair[0] != pair[1])
}

pub(crate) fn retained(
    data: &crate::pbf::Imported,
    main_ids: &[i64],
    assigned: &[i64],
    segments: &[Segment],
    specs: &[Spec],
    network_specs: &[Spec],
) -> Result<Value, String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    validate_specs(specs)?;
    validate_specs(network_specs)?;
    let main = unique(main_ids)?;
    let seen = unique(assigned)?;
    // Validate the source traversal without building a second coordinate table.
    if !distinct(&order.nodes)
        || order.nodes.iter().any(|id| {
            data.nodes
                .get(id)
                .is_none_or(|n| !n.lon.is_finite() || !n.lat.is_finite())
        })
    {
        return Err("invalid or duplicate projection node".into());
    }
    if !distinct(&order.ways) {
        return Err("duplicate projection way".into());
    }
    if !distinct(&order.relations) {
        return Err("duplicate projection relation".into());
    }
    let relations = order.relations.iter().map(|id| {
        let members = &data.relations[id].members;
        let ids = |kind: &str| {
            members
                .iter()
                .filter(|m| m.kind == kind)
                .filter_map(|m| m.r#ref)
                .collect()
        };
        Relation {
            id: *id,
            way_ids: ids("way"),
            node_ids: ids("node"),
        }
    });
    project(
        main,
        seen,
        segments,
        specs,
        network_specs,
        relations,
        |id| data.nodes.get(&id).map(|n| [n.lon, n.lat]),
        |id| data.node_tags.get(&id),
        |id| data.ways.get(&id).map(|w| w.nodes.as_slice()),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn retained(data: &crate::pbf::Imported, options: Value) -> Result<Value, String> {
        #[derive(Deserialize)]
        struct Options {
            main_way_ids: Vec<i64>,
            assigned_node_ids: Vec<i64>,
            segments: Vec<Segment>,
            feature_specs: Vec<Spec>,
            network_feature_specs: Vec<Spec>,
        }
        let o: Options = serde_json::from_value(options).unwrap();
        super::retained(
            data,
            &o.main_way_ids,
            &o.assigned_node_ids,
            &o.segments,
            &o.feature_specs,
            &o.network_feature_specs,
        )
    }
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
                .map(|n| (n.id, n.tags.strings().collect()))
                .collect(),
            ways: source
                .ways
                .iter()
                .map(|w| {
                    (
                        w.id,
                        crate::raw::RawWay {
                            id: w.id,
                            nodes: w.nodes.clone().into(),
                            tags: Default::default(),
                            name_key: Default::default(),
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
                all_nodes_unordered: false,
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
    fn untagged_candidates_preserve_order_and_way_precedence() {
        let rule = json!([{"kind":"any","tags":[],"present_tags":[],"variants":[]}]);
        let request = serde_json::from_value(json!({
            "schema_version":13,
            "nodes":[{"id":2,"lon":1.0,"lat":0.0,"tags":{}},
                     {"id":1,"lon":0.0,"lat":0.0,"tags":{}},
                     {"id":3,"lon":0.5,"lat":1.0,"tags":{}}],
            "ways":[{"id":10,"nodes":[2,1,2]}],
            "relations":[{"id":20,"way_ids":[10],"node_ids":[3,2,3]}],
            "main_way_ids":[10],"assigned_node_ids":[],
            "segments":[{"nodes":[1,2],"length_m":100.0,"start_distance_m":0.0}],
            "feature_specs":rule,"network_feature_specs":rule
        }))
        .unwrap();
        let result = build(request).unwrap();
        let events = result["events"].as_array().unwrap();
        assert_eq!(
            events
                .iter()
                .map(|e| e["node_id"].as_i64().unwrap())
                .collect::<Vec<_>>(),
            [1, 2, 3]
        );
        assert_eq!(events[1]["match_method"], "network_node_projection");
        assert_eq!(events[2]["match_method"], "relation_node_projection");
    }

    #[test]
    fn uniqueness_check_keeps_unsorted_input_order() {
        let ids = [3, 1, 2];
        assert!(distinct(&ids));
        assert_eq!(ids, [3, 1, 2]);
        assert!(!distinct(&[2, 1, 2]));
        assert!(!distinct(&[1, 1]));
    }

    #[test]
    fn square_uses_reference_runtime_power_rounding() {
        let x = std::hint::black_box(-0.19560765443721428_f64);
        // The system pow used by Python can agree with multiplication
        // (macOS) or round one ULP higher (glibc). Keep the reference
        // exponent opaque independently of the implementation under test.
        let exponent = std::hint::black_box(2.0_f64);
        let reference = x.powf(exponent);
        assert_eq!(square(x).to_bits(), reference.to_bits());
        assert!(reference.to_bits().abs_diff((x * x).to_bits()) <= 1);
    }
    #[test]
    fn collapsed_geometry_projects_to_segment_start() {
        let a = [10., 51.];
        assert_eq!(projection([10.1, 51.1], a, a).unwrap().1, 0.);
    }
}
