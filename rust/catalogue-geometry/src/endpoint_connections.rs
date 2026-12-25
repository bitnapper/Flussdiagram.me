//! Directed endpoint receiver/continuation selection, after standing-area choice.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
type Tags = HashMap<String, String>;
use crate::Node;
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
    direct_reference: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: Tags,
    members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct IndexEntry {
    way_id: i64,
    relation_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RiverId {
    way_id: i64,
    river_id: Option<String>,
}
#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Mouth,
    Source,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: Mode,
    path: Vec<i64>,
    main_way_ids: Vec<i64>,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    relation_index: Option<Vec<IndexEntry>>,
    way_river_ids: Vec<RiverId>,
}
#[derive(Serialize)]
struct Receiver {
    object_type: &'static str,
    osm_id: i64,
    name: Option<String>,
    kind: Option<String>,
    bank: Option<&'static str>,
    wikidata_id: Option<String>,
    flow_direction: Option<String>,
    connection_kind: Option<&'static str>,
    river_id: Option<String>,
    metadata_relation_id: Option<i64>,
}
fn get<'a>(t: &'a Tags, k: &str) -> Option<&'a str> {
    t.get(k).map(String::as_str)
}
fn truth(v: Option<&str>) -> bool {
    v.is_some_and(|s| !s.is_empty())
}
fn or(a: Option<&str>, b: Option<&str>) -> Option<String> {
    if truth(a) {
        a.map(str::to_owned)
    } else {
        b.map(str::to_owned)
    }
}
fn kind(t: &Tags) -> Option<String> {
    if crate::raw::marine(
        get(t, "natural").unwrap_or(""),
        get(t, "water").unwrap_or(""),
    ) {
        Some("sea".into())
    } else if get(t, "natural") == Some("water") {
        Some(
            get(t, "water")
                .filter(|s| !s.is_empty())
                .unwrap_or("water")
                .into(),
        )
    } else {
        get(t, "water")
            .filter(|s| !s.is_empty())
            .or_else(|| get(t, "waterway").filter(|s| !s.is_empty()))
            .map(str::to_owned)
    }
}
fn flowing(t: &Tags, main: bool) -> bool {
    crate::shared_data::flowing_kind(t.get("waterway").map(String::as_str).unwrap_or(""), main)
}
fn relation_for<'a>(
    w: &Way,
    index: &HashMap<i64, Vec<i64>>,
    relations: &HashMap<i64, &'a Relation>,
) -> Option<&'a Relation> {
    let mut counts: HashMap<i64, usize> = HashMap::new();
    for id in index.get(&w.id).into_iter().flatten() {
        if get(&relations[id].tags, "waterway") == Some("fairway") {
            continue;
        }
        *counts.entry(*id).or_default() += 1;
    }
    counts
        .into_iter()
        .min_by_key(|(id, count)| {
            let r = relations[id];
            let q = get(&r.tags, "wikidata");
            (
                !(truth(get(&w.tags, "wikidata")) && q == get(&w.tags, "wikidata")),
                !truth(q),
                std::cmp::Reverse(*count),
                !truth(get(&r.tags, "name")),
                *id,
            )
        })
        .map(|(id, _)| relations[&id])
}
fn bank(
    mouth: i64,
    upstream: i64,
    w: &Way,
    nodes: &crate::node_store::Nodes,
) -> Result<Option<&'static str>, String> {
    let Some(i) = w.nodes.iter().position(|n| *n == mouth) else {
        return Ok(None);
    };
    let Some(down) = w.nodes.get(i + 1).and_then(|n| nodes.get(n)) else {
        return Ok(None);
    };
    let Some(up) = nodes.get(&upstream) else {
        return Ok(None);
    };
    let m = nodes
        .get(&mouth)
        .ok_or("missing mouth node for receiver bank")?;
    // Match Python radians multiplication and the original operation order.
    let scale = (m.lat * (std::f64::consts::PI / 180.0)).cos();
    let flow_x = (down.lon - m.lon) * scale;
    let flow_y = down.lat - m.lat;
    let target_x = (up.lon - m.lon) * scale;
    let target_y = up.lat - m.lat;
    let cross = flow_x * target_y - flow_y * target_x;
    Ok(if cross.abs() < 1e-15 {
        None
    } else if cross > 0.0 {
        Some("left")
    } else {
        Some("right")
    })
}
fn build(r: Request) -> Result<Value, String> {
    build_with(r, None)
}
fn build_with(r: Request, retained: Option<&crate::pbf::Imported>) -> Result<Value, String> {
    if r.schema_version != 22 || r.path.is_empty() {
        return Err("invalid endpoint connections schema or empty path".into());
    }
    if r.main_way_ids.windows(2).any(|w| w[0] >= w[1]) {
        return Err("main way IDs must be sorted and unique".into());
    }
    let main: HashSet<_> = r.main_way_ids.into_iter().collect();
    let nodes = crate::branch_geometry::coordinates(r.nodes, retained)
        .map_err(|_| "invalid or duplicate endpoint node")?;
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.id, w).is_some() {
            return Err("duplicate endpoint way".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in &r.relations {
        if rel
            .members
            .iter()
            .any(|m| m.direct_reference.is_some() && m.direct_reference != m.reference)
        {
            return Err("inconsistent direct member reference".into());
        }
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate endpoint relation".into());
        }
    }
    let mut index: HashMap<i64, Vec<i64>> = HashMap::new();
    if let Some(entries) = r.relation_index {
        for e in entries {
            if e.relation_ids.iter().any(|id| !relations.contains_key(id))
                || index.insert(e.way_id, e.relation_ids).is_some()
            {
                return Err("invalid endpoint relation index".into());
            }
        }
    } else {
        for rel in &r.relations {
            if get(&rel.tags, "type") != Some("waterway") && !rel.tags.contains_key("waterway") {
                continue;
            }
            let ids: HashSet<_> = rel
                .members
                .iter()
                .filter(|m| m.object_type.as_deref() == Some("way"))
                .filter_map(|m| m.reference)
                .collect();
            for id in ids {
                index.entry(id).or_default().push(rel.id);
            }
        }
    }
    let mut river_ids = HashMap::new();
    for id in r.way_river_ids {
        if river_ids.insert(id.way_id, id.river_id).is_some() {
            return Err("duplicate endpoint river ID".into());
        }
    }
    let empty = Tags::new();
    let receiver = if r.mode == Mode::Source {
        let source = *r.path.last().unwrap();
        let external: Vec<_> = r
            .ways
            .iter()
            .filter(|w| {
                !main.contains(&w.id) && w.nodes.contains(&source) && flowing(&w.tags, true)
            })
            .collect();
        if external.len() != 1 {
            None
        } else {
            let w = external[0];
            if w.nodes.len() < 2
                || w.nodes.last() != Some(&source)
                || w.nodes.iter().filter(|n| **n == source).count() != 1
            {
                None
            } else {
                let rel = relation_for(w, &index, &relations);
                let tags = rel.map_or(&empty, |r| &r.tags);
                let q = or(get(tags, "wikidata"), get(&w.tags, "wikidata"));
                let rid = if truth(q.as_deref()) {
                    q.clone()
                } else if let Some(rel) = rel {
                    Some(format!("R{}", rel.id))
                } else {
                    river_ids.get(&w.id).cloned().flatten()
                };
                Some(Receiver {
                    object_type: "way",
                    osm_id: w.id,
                    name: or(get(&w.tags, "name"), get(tags, "name")),
                    kind: kind(&w.tags).or_else(|| kind(tags)),
                    bank: None,
                    wikidata_id: q,
                    flow_direction: None,
                    connection_kind: Some("continuation"),
                    river_id: rid,
                    metadata_relation_id: rel.map(|r| r.id),
                })
            }
        }
    } else {
        let mouth = r.path[0];
        let upstream = r.path.get(1).copied();
        let mut candidates = Vec::new();
        let external: HashSet<_> = r
            .ways
            .iter()
            .filter(|w| !main.contains(&w.id) && w.nodes.contains(&mouth) && flowing(&w.tags, true))
            .map(|w| w.id)
            .collect();
        let outgoing_only = !external.is_empty()
            && r.ways.iter().filter(|w| external.contains(&w.id)).all(|w| {
                w.nodes.len() >= 2
                    && w.nodes.first() == Some(&mouth)
                    && w.nodes.iter().filter(|n| **n == mouth).count() == 1
            });
        for w in &r.ways {
            if main.contains(&w.id) || get(&w.tags, "waterway") == Some("fairway") {
                continue;
            }
            let Some(i) = w.nodes.iter().position(|n| *n == mouth) else {
                continue;
            };
            let rel = relation_for(w, &index, &relations);
            let tags = rel.map_or(&empty, |r| &r.tags);
            let k = kind(&w.tags).or_else(|| kind(tags));
            if k.is_none() {
                continue;
            }
            let down = flowing(&w.tags, false) && i + 1 < w.nodes.len();
            if !down
                && get(&w.tags, "natural") != Some("water")
                && !truth(get(&w.tags, "water"))
                && get(&w.tags, "natural") != Some("coastline")
            {
                continue;
            }
            let name = or(get(&w.tags, "name"), get(tags, "name"));
            let q = or(get(tags, "wikidata"), get(&w.tags, "wikidata"));
            let rid = if let Some(rel) = rel {
                q.as_deref()
                    .filter(|s| !s.is_empty())
                    .map(str::to_owned)
                    .or_else(|| Some(format!("R{}", rel.id)))
            } else {
                w.tags.get("wikidata").cloned()
            };
            let receiver = Receiver {
                object_type: "way",
                osm_id: w.id,
                name,
                kind: k,
                bank: if down {
                    if let Some(up) = upstream {
                        bank(mouth, up, w, &nodes)?
                    } else {
                        None
                    }
                } else {
                    None
                },
                wikidata_id: q,
                flow_direction: None,
                connection_kind: if down && i == 0 && outgoing_only && external.contains(&w.id) {
                    Some("continuation")
                } else {
                    None
                },
                river_id: rid,
                metadata_relation_id: rel.map(|r| r.id),
            };
            candidates.push((!down, !truth(receiver.name.as_deref()), receiver));
        }
        candidates.sort_by_key(|(p, n, c)| (*p, *n, c.osm_id));
        if !candidates.is_empty() {
            Some(candidates.remove(0).2)
        } else {
            r.relations
                .iter()
                .find(|rel| {
                    get(&rel.tags, "waterway") != Some("fairway")
                        && (get(&rel.tags, "natural") == Some("water")
                            || truth(get(&rel.tags, "water")))
                        && rel
                            .members
                            .iter()
                            .filter(|m| m.object_type.as_deref() == Some("way"))
                            .filter_map(|m| m.direct_reference)
                            .any(|id| ways.get(&id).is_some_and(|w| w.nodes.contains(&mouth)))
                })
                .map(|rel| Receiver {
                    object_type: "relation",
                    osm_id: rel.id,
                    name: rel.tags.get("name").cloned(),
                    kind: kind(&rel.tags),
                    bank: None,
                    wikidata_id: rel.tags.get("wikidata").cloned(),
                    flow_direction: None,
                    connection_kind: None,
                    river_id: None,
                    metadata_relation_id: Some(rel.id),
                })
        }
    };
    Ok(json!({"schema_version":1,"receiver":receiver}))
}
/// Retained models bypass the temporary full-dataset JSON tree.
/// Build and validate the same typed request as the external Schema-22 API.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RetainedOptions {
    mode: Mode,
    path: Vec<i64>,
    main_way_ids: Vec<i64>,
    relation_index: Option<Vec<IndexEntry>>,
    way_river_ids: Vec<RiverId>,
}
pub(crate) fn retained(data: &crate::pbf::Imported, options: Value) -> Result<Value, String> {
    let options: RetainedOptions = serde_json::from_value(options).map_err(|e| e.to_string())?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    // Both the directed candidates and the fallback waterbody relation
    // require a way touching this endpoint. Keep main ways for the fallback.
    let endpoint = match options.mode {
        Mode::Mouth => options.path.first(),
        Mode::Source => options.path.last(),
    }
    .ok_or("invalid endpoint connections schema or empty path")?;
    let ways: Vec<_> = order
        .ways
        .iter()
        .filter_map(|id| {
            let w = &data.ways[id];
            w.nodes.contains(endpoint).then(|| Way {
                id: *id,
                nodes: w.nodes.to_vec(),
                tags: w.tags.strings().collect(),
            })
        })
        .collect();
    let touching: HashSet<_> = ways.iter().map(|w| w.id).collect();
    // An explicit index can reference any relation and must still be validated.
    let explicit = options.relation_index.is_some();
    build_with(
        Request {
            schema_version: 22,
            mode: options.mode,
            path: options.path,
            main_way_ids: options.main_way_ids,
            relation_index: options.relation_index,
            way_river_ids: options.way_river_ids,
            nodes: Vec::new(),
            ways,
            relations: order
                .relations
                .iter()
                .filter(|id| {
                    explicit
                        || data.relations[id].members.iter().any(|m| {
                            m.kind == "way" && m.r#ref.is_some_and(|id| touching.contains(&id))
                        })
                })
                .map(|id| {
                    let r = &data.relations[id];
                    Relation {
                        id: *id,
                        tags: r.tags.strings().collect(),
                        members: r
                            .members
                            .iter()
                            .filter(|m| {
                                m.kind == "way" && m.r#ref.is_some_and(|id| touching.contains(&id))
                            })
                            .map(|m| Member {
                                object_type: Some(m.kind.clone()),
                                reference: m.r#ref,
                                direct_reference: m.r#ref,
                            })
                            .collect(),
                    }
                })
                .collect(),
        },
        Some(data),
    )
}

pub fn run() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid endpoint connections request: {e}"))?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fairway_at_the_mouth_does_not_hide_the_sea() {
        let request = json!({"schema_version":22,"mode":"mouth","path":[1,2],
            "main_way_ids":[10],"nodes":[{"id":1,"lon":0.,"lat":0.},
                {"id":2,"lon":1.,"lat":1.},{"id":3,"lon":2.,"lat":0.}],
            "ways":[{"id":10,"nodes":[2,1],"tags":{"waterway":"river"}},
                {"id":11,"nodes":[1,3],"tags":{"waterway":"fairway","name":"Fahrrinne"}},
                {"id":12,"nodes":[1,3],"tags":{"natural":"coastline"}}],
            "relations":[],"way_river_ids":[]});
        let result = build(serde_json::from_value(request).unwrap()).unwrap();
        assert_eq!(result["receiver"]["kind"], "sea");
        assert_eq!(result["receiver"]["osm_id"], 12);
    }

    #[test]
    fn retained_matches_json_for_modes_metadata_missing_members_and_validation() {
        let source = json!({"schema_version":22,"mode":"mouth","path":[1,2],
            "main_way_ids":[10],"nodes":[{"id":1,"lon":0.,"lat":0.},
                {"id":2,"lon":1.,"lat":1.},{"id":3,"lon":2.,"lat":0.}],
            "ways":[{"id":10,"nodes":[2,1],"tags":{"waterway":"stream","wikidata":"Q1"}},
                {"id":11,"nodes":[1,3,99],"tags":{"waterway":"river","name":"","wikidata":"Q2"}}],
            "relations":[{"id":20,"tags":{"type":"waterway","name":"Parent"},"members":[
                {"object_type":"way","reference":11,"direct_reference":11},
                {"object_type":"way","reference":999,"direct_reference":999},
                {"object_type":"node","reference":3,"direct_reference":3},
                {"object_type":"way","reference":null,"direct_reference":null}]}],
            "relation_index":[{"way_id":11,"relation_ids":[20]}],
            "way_river_ids":[{"way_id":11,"river_id":"R20"}]});
        let r: Request = serde_json::from_value(source.clone()).unwrap();
        let mut data = crate::pbf::Imported {
            nodes: r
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
            ways: r
                .ways
                .iter()
                .map(|w| {
                    (
                        w.id,
                        crate::raw::RawWay {
                            id: w.id,
                            nodes: w.nodes.clone().into(),
                            tags: w
                                .tags
                                .iter()
                                .map(|(k, v)| (k.clone(), v.clone()))
                                .collect::<crate::raw::Tags>()
                                .into(),
                            name_key: Default::default(),
                        },
                    )
                })
                .collect(),
            relations: r
                .relations
                .iter()
                .map(|r| {
                    (
                        r.id,
                        crate::raw::Relation {
                            id: r.id,
                            tags: r.tags.iter().map(|(k, v)| (k.clone(), v.clone())).collect(),
                            members: r
                                .members
                                .iter()
                                .map(|m| crate::raw::Member {
                                    kind: m.object_type.clone().unwrap(),
                                    r#ref: m.reference,
                                    role: None,
                                })
                                .collect(),
                        },
                    )
                })
                .collect(),
            node_tags: Default::default(),
            tag_orders: None,
            order: Some(crate::pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: vec![1, 2, 3],
                ways: vec![10, 11],
                relations: vec![20],
            }),
        };
        for mode in ["mouth", "source"] {
            for change in [
                "base",
                "automatic_index",
                "bad_index",
                "unsorted_main",
                "empty_path",
                "duplicate_node",
            ] {
                let mut full = source.clone();
                full["mode"] = json!(mode);
                match change {
                    "automatic_index" => full["relation_index"] = Value::Null,
                    "bad_index" => full["relation_index"][0]["relation_ids"] = json!([999]),
                    "unsorted_main" => full["main_way_ids"] = json!([11, 10]),
                    "empty_path" => full["path"] = json!([]),
                    "duplicate_node" => {
                        let duplicate = full["nodes"][0].clone();
                        full["nodes"].as_array_mut().unwrap().push(duplicate);
                        data.order.as_mut().unwrap().nodes.push(1);
                    }
                    _ => {}
                }
                let mut options = full.clone();
                for key in ["schema_version", "nodes", "ways", "relations"] {
                    options.as_object_mut().unwrap().remove(key);
                }
                assert_eq!(
                    retained(&data, options),
                    build(serde_json::from_value(full).unwrap()),
                    "{mode}/{change}"
                );
                data.order.as_mut().unwrap().nodes.truncate(3);
            }
        }
    }
    #[test]
    fn only_outgoing_mouth_ports_form_a_continuation() {
        for (other_nodes, expected) in [
            (vec![2, 4], Some("continuation")),
            (vec![4, 2], None),
            (vec![4, 2, 3], None),
            (vec![2, 4, 2, 3], None),
            (vec![2], None),
        ] {
            let request = json!({"schema_version":22,"mode":"mouth","path":[2,1],
                "main_way_ids":[10], "nodes":[
                    {"id":1,"lon":0.,"lat":1.},{"id":2,"lon":0.,"lat":0.},
                    {"id":3,"lon":0.,"lat":-1.},{"id":4,"lon":1.,"lat":-1.}],
                "ways":[{"id":10,"nodes":[1,2],"tags":{"waterway":"stream"}},
                    {"id":20,"nodes":[2,3],"tags":{"waterway":"stream","name":"A"}},
                    {"id":30,"nodes":other_nodes,"tags":{"waterway":"stream","name":"B"}}],
                "relations":[],"relation_index":null,"way_river_ids":[]});
            let result = build(serde_json::from_value(request).unwrap()).unwrap();
            assert_eq!(result["receiver"]["osm_id"], 20);
            assert_eq!(result["receiver"]["connection_kind"].as_str(), expected);
        }
    }
    #[test]
    fn empty_last_or_value_is_preserved() {
        assert_eq!(or(Some(""), Some("")), Some("".into()));
        assert_eq!(or(Some("Q1"), Some("")), Some("Q1".into()));
    }
    #[test]
    fn pressure_is_only_a_main_connector() {
        let t = HashMap::from([("waterway".into(), "pressurised".into())]);
        assert!(flowing(&t, true));
        assert!(!flowing(&t, false));
    }
}
