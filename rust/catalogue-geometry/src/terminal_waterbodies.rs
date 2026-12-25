//! Source and mouth area selection. These historical ring rules are not GEOS.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

use crate::raw::Tags;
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
    tags: Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<i64>,
    role: Option<String>,
}
impl Member {
    fn role(&self) -> &str {
        self.role
            .as_deref()
            .filter(|s| !s.is_empty())
            .unwrap_or("outer")
    }
    fn way_id(&self) -> Option<i64> {
        if self.object_type.as_deref() == Some("way") {
            self.reference
        } else {
            None
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: Tags,
    members: Vec<Member>,
}
#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Source,
    Mouth,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: Mode,
    node_id: i64,
    main_way_ids: Vec<i64>,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
}
#[derive(Serialize)]
struct Candidate {
    object_type: &'static str,
    osm_id: i64,
    name: Option<String>,
    kind: Option<String>,
    bank: Option<String>,
    wikidata_id: Option<String>,
}
fn tag<'a>(tags: &'a Tags, key: &str) -> Option<&'a str> {
    tags.get(key).map(|v| v.as_str())
}
fn present(value: Option<&str>) -> bool {
    value.is_some_and(|v| !v.is_empty())
}
fn flowing(tags: &Tags) -> bool {
    crate::raw::flowing_area(
        tag(tags, "water").unwrap_or(""),
        tag(tags, "waterway").unwrap_or(""),
    )
}
fn area(tags: &Tags, source: bool) -> bool {
    (tag(tags, "natural") == Some("water")
        || present(tag(tags, "water"))
        || (source && tag(tags, "natural") == Some("wetland")))
        && tag(tags, "waterway") != Some("fairway")
        && !flowing(tags)
        && crate::raw::area_event_kind(tag(tags, "water").unwrap_or("")).is_none()
        && (source
            || !matches!(
                tag(tags, "waterway"),
                Some("river" | "stream" | "canal" | "ditch" | "drain")
            ))
}
fn kind(tags: &Tags, source: bool) -> Option<String> {
    let value = if source && tag(tags, "natural") == Some("wetland") {
        Some(
            tag(tags, "wetland")
                .filter(|s| !s.is_empty())
                .unwrap_or("wetland"),
        )
    } else if crate::raw::marine(
        tag(tags, "natural").unwrap_or(""),
        tag(tags, "water").unwrap_or(""),
    ) {
        Some("sea")
    } else if tag(tags, "natural") == Some("water") {
        Some(
            tag(tags, "water")
                .filter(|s| !s.is_empty())
                .unwrap_or("water"),
        )
    } else if present(tag(tags, "water")) {
        tag(tags, "water")
    } else if present(tag(tags, "waterway")) {
        tag(tags, "waterway")
    } else {
        None
    };
    value.map(str::to_owned)
}
fn candidate(object_type: &'static str, osm_id: i64, tags: &Tags, source: bool) -> Candidate {
    Candidate {
        object_type,
        osm_id,
        name: tags.get("name").map(ToString::to_string),
        kind: kind(tags, source),
        bank: None,
        wikidata_id: tags.get("wikidata").map(ToString::to_string),
    }
}
fn point_in_ring([px, py]: [f64; 2], ring: &[[f64; 2]]) -> bool {
    if ring.len() < 4 || ring.first() != ring.last() {
        return false;
    }
    let mut inside = false;
    for pair in ring.windows(2) {
        let ([ax, ay], [bx, by]) = (pair[0], pair[1]);
        let cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax);
        // Python tests `abs(cross) > tolerance` first; preserve its NaN behavior
        // even when arithmetic on finite, extreme coordinates overflows.
        let off_segment = cross.abs() > 1e-12;
        if !off_segment
            && ax.min(bx) - 1e-12 <= px
            && px <= ax.max(bx) + 1e-12
            && ay.min(by) - 1e-12 <= py
            && py <= ay.max(by) + 1e-12
        {
            return true;
        }
        if (ay > py) != (by > py) {
            let x = ax + (py - ay) * (bx - ax) / (by - ay);
            if x > px {
                inside = !inside;
            }
        }
    }
    inside
}
fn closed_rings<'a>(
    ids: &[i64],
    ways: &impl Fn(&i64) -> Option<&'a [i64]>,
    nodes: &impl Fn(&i64) -> Option<[f64; 2]>,
) -> Vec<Vec<[f64; 2]>> {
    let mut remaining: Vec<_> = ids
        .iter()
        .filter_map(ways)
        .filter(|way| way.len() >= 2)
        .map(|way| way.to_vec())
        .collect();
    let mut rings = Vec::new();
    while !remaining.is_empty() {
        let mut ids = remaining.remove(0);
        while ids.first() != ids.last() {
            let found = remaining.iter().enumerate().find_map(|(i, w)| {
                if w.first() == ids.last() {
                    Some((i, false))
                } else if w.last() == ids.last() {
                    Some((i, true))
                } else {
                    None
                }
            });
            let Some((i, reverse)) = found else {
                break;
            };
            let mut next = remaining.remove(i);
            if reverse {
                next.reverse();
            }
            ids.extend_from_slice(&next[1..]);
        }
        if ids.first() != ids.last() {
            continue;
        }
        let coordinates: Vec<_> = ids.iter().filter_map(|id| nodes(id)).collect();
        if coordinates.len() == ids.len() {
            rings.push(coordinates);
        }
    }
    rings
}
fn role_ids(relation: &Relation, role: &str) -> Vec<i64> {
    relation
        .members
        .iter()
        .filter(|m| m.role() == role)
        .filter_map(Member::way_id)
        .collect()
}
fn relation_contains<'a>(
    relation: &Relation,
    point: [f64; 2],
    ways: &impl Fn(&i64) -> Option<&'a [i64]>,
    nodes: &impl Fn(&i64) -> Option<[f64; 2]>,
) -> bool {
    closed_rings(&role_ids(relation, "outer"), ways, nodes)
        .iter()
        .any(|r| point_in_ring(point, r))
        && !closed_rings(&role_ids(relation, "inner"), ways, nodes)
            .iter()
            .any(|r| point_in_ring(point, r))
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 19 {
        return Err("unsupported terminal waterbodies schema_version".into());
    }

    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, [n.lon, n.lat]).is_some()
        {
            return Err("invalid or duplicate terminal node".into());
        }
    }

    if r.main_way_ids.windows(2).any(|w| w[0] >= w[1]) {
        return Err("main way IDs must be sorted and unique".into());
    }
    let main: HashSet<_> = r.main_way_ids.into_iter().collect();
    let mut ways = HashMap::new();
    for way in &r.ways {
        if ways.insert(way.id, way).is_some() {
            return Err("duplicate terminal way".into());
        }
    }
    select(
        r.mode,
        r.node_id,
        &|id| main.contains(id),
        |id| nodes.get(id).copied(),
        |id| ways.get(id).map(|w| w.nodes.as_slice()),
        r.ways.iter().map(|w| (w.id, w.nodes.as_slice(), &w.tags)),
        r.relations,
    )
}

fn select<'a>(
    mode: Mode,
    node_id: i64,
    main: &impl Fn(&i64) -> bool,
    nodes: impl Fn(&i64) -> Option<[f64; 2]>,
    ways: impl Fn(&i64) -> Option<&'a [i64]>,
    ordered_ways: impl Iterator<Item = (i64, &'a [i64], &'a Tags)>,
    relations: impl IntoIterator<Item = Relation>,
) -> Result<Value, String> {
    let source = mode == Mode::Source;
    let point = nodes(&node_id).ok_or("missing terminal node")?;
    let mut seen = HashSet::new();
    let mut suppressed = HashSet::new();
    let mut candidates = Vec::new();
    for relation in relations {
        if !seen.insert(relation.id) {
            return Err("duplicate terminal relation".into());
        }
        if tag(&relation.tags, "type") != Some("multipolygon") || !area(&relation.tags, source) {
            continue;
        }
        if source {
            // Any member role can prove node contact, even with incomplete geometry.
            let ids: HashSet<_> = relation.members.iter().filter_map(Member::way_id).collect();
            if !ids
                .iter()
                .any(|id| ways(id).is_some_and(|w| w.contains(&node_id)))
                && !relation_contains(&relation, point, &ways, &nodes)
            {
                continue;
            }
            suppressed.extend(ids);
        } else {
            let members: Vec<_> = relation
                .members
                .iter()
                .filter(|m| {
                    m.object_type.as_deref() == Some("way") && matches!(m.role(), "outer" | "inner")
                })
                .collect();
            let ids: Vec<_> = members.iter().filter_map(|m| m.reference).collect();
            // Suppress tagged members even when their parent is incomplete/rejected.
            suppressed.extend(&ids);
            if ids.is_empty()
                || ids.len() != members.len()
                || ids.iter().any(|id| {
                    ways(id).is_none_or(|w| w.len() < 2 || w.iter().any(|n| nodes(n).is_none()))
                })
            {
                continue;
            }
            let complete = ["outer", "inner"].iter().all(|role| {
                let ids = role_ids(&relation, role);
                closed_rings(&ids, &ways, &nodes)
                    .iter()
                    .map(|ring| ring.len() - 1)
                    .sum::<usize>()
                    == ids
                        .iter()
                        .map(|id| ways(id).unwrap().len() - 1)
                        .sum::<usize>()
            });
            if !complete || !relation_contains(&relation, point, &ways, &nodes) {
                continue;
            }
        }
        candidates.push(candidate("relation", relation.id, &relation.tags, source));
    }
    for (id, ids, tags) in ordered_ways {
        if suppressed.contains(&id)
            || (source && main(&id))
            || !area(tags, source)
            || ids.len() < 4
            || ids.first() != ids.last()
        {
            continue;
        }
        if !source && ids.iter().any(|n| nodes(n).is_none()) {
            continue;
        }
        let ring: Vec<_> = ids.iter().filter_map(|id| nodes(id)).collect();
        if !(source && ids.contains(&node_id)) && !point_in_ring(point, &ring) {
            continue;
        }
        candidates.push(candidate("way", id, tags, source));
    }
    if source {
        candidates.sort_by_key(|c| {
            (
                !present(c.name.as_deref()),
                !present(c.wikidata_id.as_deref()),
                c.object_type != "relation",
                c.osm_id,
            )
        });
    } else {
        candidates.sort_by_key(|c| {
            (
                c.object_type != "relation",
                !present(c.name.as_deref()),
                c.osm_id,
            )
        });
    }
    Ok(json!({"schema_version":1,"candidates":candidates}))
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid terminal waterbodies request: {e}"))?;
    build(request)
}

/// Use the same validated selector without materializing a serde_json tree for
/// every node, way and relation of an already imported model dataset.
pub(crate) fn retained(
    data: &crate::pbf::Imported,
    main_way_ids: &std::collections::BTreeSet<i64>,
    node_id: i64,
    mode: &str,
) -> Result<Value, String> {
    let mode = match mode {
        "source" => Mode::Source,
        "mouth" => Mode::Mouth,
        _ => return Err("invalid terminal waterbodies mode".into()),
    };
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let source = mode == Mode::Source;
    // Keep relation order and all roles, including incomplete members. Only
    // materialize one potential area at a time, borrowing even untagged ways.
    let relations = order.relations.iter().filter_map(|id| {
        let r = &data.relations[id];
        if tag(&r.tags, "type") != Some("multipolygon") || !area(&r.tags, source) {
            return None;
        }
        Some(Relation {
            id: *id,
            tags: r.tags.clone(),
            members: r
                .members
                .iter()
                .map(|m| Member {
                    object_type: Some(m.kind.clone()),
                    reference: m.r#ref,
                    role: m.role.clone(),
                })
                .collect(),
        })
    });
    select(
        mode,
        node_id,
        &|id| main_way_ids.contains(id),
        |id| data.nodes.get(id).map(|n| [n.lon, n.lat]),
        |id| data.ways.get(id).map(|w| w.nodes.as_slice()),
        order.ways.iter().map(|id| {
            let w = &data.ways[id];
            (*id, w.nodes.as_slice(), w.tags.as_ref())
        }),
        relations,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_matches_json_for_source_mouth_and_incomplete_members() {
        let mut data = crate::pbf::Imported {
            nodes: [(1, (0., 0.)), (2, (1., 0.)), (3, (1., 1.)), (4, (0., 1.))]
                .into_iter()
                .map(|(id, (lon, lat))| (id, crate::Node { id, lon, lat }))
                .collect(),
            ways: Default::default(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: Some(crate::pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: vec![4, 2, 1, 3],
                ways: vec![10],
                relations: vec![20],
            }),
        };
        data.ways.insert(
            10,
            crate::raw::RawWay {
                id: 10,
                nodes: vec![1, 2, 3, 4, 1].into(),
                tags: crate::raw::Tags::from([
                    ("natural".into(), "water".into()),
                    ("name".into(), "See".into()),
                ])
                .into(),
                name_key: "see".into(),
            },
        );
        for role in [
            None,
            Some(""),
            Some("outer"),
            Some("inner"),
            Some("unknown"),
        ] {
            for reference in [Some(10), Some(99), None] {
                data.relations.insert(
                    20,
                    crate::raw::Relation {
                        id: 20,
                        tags: [
                            ("type".into(), "multipolygon".into()),
                            ("natural".into(), "water".into()),
                        ]
                        .into(),
                        members: vec![crate::raw::Member {
                            kind: "way".into(),
                            r#ref: reference,
                            role: role.map(str::to_owned),
                        }],
                    },
                );
                for mode in ["source", "mouth"] {
                    let order = data.order.as_ref().unwrap();
                    let request = json!({"schema_version":19,"mode":mode,"node_id":1,"main_way_ids":[10],
                        "nodes":order.nodes.iter().map(|id| { let n = &data.nodes.at(id); json!({"id":id,"lon":n.lon,"lat":n.lat}) }).collect::<Vec<_>>(),
                        "ways":order.ways.iter().map(|id| { let w = &data.ways[id]; json!({"id":id,"nodes":w.nodes,"tags":w.tags}) }).collect::<Vec<_>>(),
                        "relations":order.relations.iter().map(|id| { let r = &data.relations[id]; json!({"id":id,"tags":r.tags,"members":r.members.iter().map(|m|json!({"object_type":m.kind,"reference":m.r#ref,"role":m.role})).collect::<Vec<_>>()}) }).collect::<Vec<_>>()});
                    assert_eq!(
                        retained(&data, &[10].into(), 1, mode).unwrap(),
                        build(serde_json::from_value(request).unwrap()).unwrap()
                    );
                }
            }
        }
        assert!(retained(&data, &Default::default(), 99, "source").is_err());
        assert!(retained(&data, &Default::default(), 1, "invalid").is_err());
    }
    #[test]
    fn boundary_tolerance_is_not_geos_covers() {
        let ring = [[0., 0.], [1., 0.], [1., 1.], [0., 1.], [0., 0.]];
        assert!(point_in_ring([-5e-13, 0.5], &ring));
        assert!(!point_in_ring([-2e-12, 0.5], &ring));
        assert!(!point_in_ring([0.5, 0.5], &ring[..4]));
    }
    #[test]
    fn reversed_fragments_keep_member_order() {
        let ways = [
            Way {
                id: 10,
                nodes: vec![1, 2, 3],
                tags: Tags::new(),
            },
            Way {
                id: 11,
                nodes: vec![1, 4, 3],
                tags: Tags::new(),
            },
        ];
        let index: HashMap<_, _> = ways.iter().map(|w| (w.id, w.nodes.as_slice())).collect();
        let nodes = HashMap::from([(1, [0., 0.]), (2, [1., 0.]), (3, [1., 1.]), (4, [0., 1.])]);
        assert_eq!(
            closed_rings(&[10, 11], &|id| index.get(id).copied(), &|id| nodes
                .get(id)
                .copied()),
            vec![vec![[0., 0.], [1., 0.], [1., 1.], [0., 1.], [0., 0.]]]
        );
    }
}
