//! Dependency-complete packets from retained data, without whole-dataset JSON copies.
use crate::{pbf, raw};
use serde_json::{json, Value};
use std::collections::HashSet;

fn integer(v: &Value) -> Result<i64, String> {
    v.as_i64()
        .ok_or_else(|| "invalid retained geometry ID".into())
}
fn route_nodes(packet: &Value) -> Result<HashSet<i64>, String> {
    let mut ids = HashSet::new();
    if let Some(path) = packet["path"].as_array() {
        for p in path {
            ids.insert(integer(&p["id"])?);
        }
    }
    if let Some(segments) = packet["segments"].as_array() {
        for s in segments {
            for n in s["nodes"]
                .as_array()
                .ok_or("invalid retained geometry segment")?
            {
                ids.insert(integer(n)?);
            }
        }
    }
    Ok(ids)
}
fn nodes(data: &pbf::Imported, ids: &HashSet<i64>) -> Vec<Value> {
    // Consumers only look coordinates up by ID; node packet order is irrelevant.
    // Sorting keeps diagnostics and packets deterministic without scanning all nodes.
    let mut ids: Vec<_> = ids.iter().copied().collect();
    ids.sort_unstable();
    ids.into_iter()
        .filter_map(|id| {
            data.nodes
                .get(&id)
                .map(|n| json!({"id":id,"lon":n.lon,"lat":n.lat}))
        })
        .collect()
}
fn way(data: &pbf::Imported, id: i64) -> Value {
    let w = &data.ways[&id];
    json!({"id":id,"nodes":w.nodes,"tags":w.tags})
}
fn rule_match(tags: &raw::Tags, rules: &[[String; 3]]) -> bool {
    rules
        .iter()
        .any(|r| tags.get(r[0].as_str()).map(|v| v.as_str()) == Some(r[1].as_str()))
}
fn water(tags: &raw::Tags) -> bool {
    (raw::tag(tags, "natural") == "water" || !raw::tag(tags, "water").is_empty())
        && !raw::flowing_area(raw::tag(tags, "water"), raw::tag(tags, "waterway"))
}
pub(crate) fn passages(
    data: &pbf::Imported,
    path: &[Value],
    relation_ids: &[i64],
    way_ids: &[i64],
    member_ids: &HashSet<i64>,
    route_ways: &[Value],
    route_relation: impl Fn(&raw::Relation) -> bool,
) -> Result<crate::passage_nodes::Request, String> {
    use crate::passage_nodes::{Position, Relation, Request, Way};
    let path = path
        .iter()
        .map(|p| {
            Ok(Position {
                id: integer(&p["id"])?,
                distance_m: p["distance_m"].as_f64().ok_or("invalid passage distance")?,
            })
        })
        .collect::<Result<Vec<_>, String>>()?;
    // A route may share a Wikidata ID with an independent lake. Only
    // exclude actual flow features, never the lake based on its name or ID.
    let on_route = |id: i64| route_ways.iter().any(|wid| wid.as_i64() == Some(id));
    let mut member_way_ids: Vec<_> = member_ids.iter().copied().collect();
    let mut selected_ways = HashSet::new();
    let mut relations = Vec::new();
    let mut selected_relations = Vec::new();
    for id in relation_ids {
        let r = data
            .relations
            .get(id)
            .ok_or("unknown retained passage relation")?;
        if raw::tag(&r.tags, "type") != "multipolygon" || !water(&r.tags) {
            continue;
        }
        let outer: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way" && m.role.as_deref() != Some("inner"))
            .filter_map(|m| m.r#ref)
            .collect();
        let inner: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way" && m.role.as_deref() == Some("inner"))
            .filter_map(|m| m.r#ref)
            .collect();
        if raw::flowing(raw::tag(&r.tags, "waterway"))
            && route_relation(r)
            && outer.iter().copied().any(on_route)
        {
            // Its rings must not reappear as standalone water areas.
            member_way_ids.extend(outer);
            member_way_ids.extend(inner);
            continue;
        }
        selected_ways.extend(outer.iter().chain(&inner).copied());
        relations.push(Relation {
            id: *id,
            tags: r.tags.strings().collect(),
            outer_way_ids: outer,
            inner_way_ids: inner,
        });
        selected_relations.push(*id);
    }
    let mut candidates = Vec::new();
    for id in way_ids {
        let w = data.ways.get(id).ok_or("unknown retained passage way")?;
        let kind = raw::tag(&w.tags, "waterway");
        if kind == "rapids"
            || (w.nodes.len() >= 4
                && w.nodes.first() == w.nodes.last()
                && water(&w.tags)
                && !(raw::flowing(kind) && on_route(*id)))
        {
            selected_ways.insert(*id);
            candidates.push(*id);
        }
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ways: Vec<_> = order
        .ways
        .iter()
        .filter(|id| selected_ways.contains(id))
        .map(|id| {
            let w = &data.ways[id];
            Way {
                id: *id,
                nodes: w.nodes.to_vec(),
                tags: w.tags.strings().collect(),
            }
        })
        .collect();
    Ok(Request {
        schema_version: 17,
        nodes: Vec::new(),
        ways,
        relations,
        path,
        relation_ids: selected_relations,
        way_ids: candidates,
        member_way_ids,
    })
}

pub(crate) fn structures(data: &pbf::Imported, mut packet: Value) -> Result<Value, String> {
    let way_rules: Vec<[String; 3]> =
        serde_json::from_value(packet["way_rules"].clone()).map_err(|e| e.to_string())?;
    let relation_rules: Vec<[String; 3]> =
        serde_json::from_value(packet["relation_rules"].clone()).map_err(|e| e.to_string())?;
    let mut selected_nodes = route_nodes(&packet)?;
    let mut selected_ways = HashSet::new();
    let mut selected_relations = HashSet::new();
    for p in packet["passages"]
        .as_array()
        .ok_or("missing retained passages")?
    {
        let id = integer(&p["osm_id"])?;
        if p["object_type"] == "relation" {
            selected_relations.insert(id);
        } else if p["object_type"] == "way" {
            selected_ways.insert(id);
        }
        selected_nodes.insert(integer(&p["downstream_node_id"])?);
        selected_nodes.insert(integer(&p["upstream_node_id"])?);
    }
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let mut relations = Vec::new();
    for id in &order.relations {
        let r = &data.relations[id];
        if !selected_relations.contains(id) && !rule_match(&r.tags, &relation_rules) {
            continue;
        }
        let ways: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
            .collect();
        let points: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "node")
            .filter_map(|m| m.r#ref)
            .collect();
        selected_ways.extend(ways.iter().copied());
        selected_nodes.extend(points.iter().copied());
        relations.push(json!({"id":id,"tags":r.tags,"way_ids":ways,"node_ids":points}));
    }
    let mut ways = Vec::new();
    for id in &order.ways {
        let w = &data.ways[id];
        if selected_ways.contains(id) || rule_match(&w.tags, &way_rules) {
            selected_nodes.extend(w.nodes.iter().copied());
            ways.push(way(data, *id));
        }
    }
    packet["nodes"] = Value::Array(nodes(data, &selected_nodes));
    packet["ways"] = Value::Array(ways);
    packet["relations"] = Value::Array(relations);
    Ok(packet)
}

pub(crate) fn crossings(
    data: &pbf::Imported,
    mut packet: Value,
    whitespace: &str,
) -> Result<Value, String> {
    let mut selected_nodes = route_nodes(&packet)?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let mut ways = Vec::new();
    for id in &order.ways {
        let w = &data.ways[id];
        let bridge = raw::tag(&w.tags, "bridge");
        if bridge.is_empty() || bridge == "no" {
            continue;
        }
        let tunnel = raw::tag(&w.tags, "tunnel");
        let normalized = if tunnel
            .trim_matches(|ch| whitespace.contains(ch))
            .eq_ignore_ascii_case("culvert")
        {
            "culvert"
        } else {
            ""
        };
        selected_nodes.extend(w.nodes.iter().copied());
        let mut item = way(data, *id);
        item["tunnel_normalized"] = json!(normalized);
        ways.push(item);
    }
    packet["nodes"] = Value::Array(nodes(data, &selected_nodes));
    packet["ways"] = Value::Array(ways);
    Ok(packet)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retained_passage_packet_excludes_canal_beds_but_keeps_lakes() {
        for kind in ["river", "stream", "canal", "lake", "pond", "reservoir"] {
            let tags = raw::Tags::from([
                ("natural".into(), "water".into()),
                ("water".into(), kind.into()),
            ]);
            let data = pbf::Imported {
                nodes: Default::default(),
                ways: [(
                    100,
                    raw::RawWay {
                        id: 100,
                        nodes: vec![1, 2, 3, 1].into(),
                        tags: tags.clone().into(),
                        name_key: Default::default(),
                    },
                )]
                .into(),
                relations: [(
                    200,
                    raw::Relation {
                        id: 200,
                        tags: tags
                            .into_iter()
                            .chain([("type".into(), "multipolygon".into())])
                            .collect(),
                        members: vec![raw::Member {
                            kind: "way".into(),
                            r#ref: Some(100),
                            role: Some("outer".into()),
                        }],
                    },
                )]
                .into(),
                node_tags: Default::default(),
                tag_orders: None,
                order: Some(pbf::DatasetOrder {
                    all_nodes_unordered: false,
                    nodes: vec![],
                    ways: vec![100],
                    relations: vec![200],
                }),
            };
            let kept = usize::from(matches!(kind, "lake" | "pond" | "reservoir"));
            for relation in [false, true] {
                let packet = passages(
                    &data,
                    &[],
                    if relation { &[200] } else { &[] },
                    &[100],
                    &HashSet::new(),
                    &[json!(100)],
                    |_| true,
                )
                .unwrap();
                assert_eq!(packet.ways.len(), kept, "{kind} relation={relation}");
                assert_eq!(packet.relations.len(), if relation { kept } else { 0 });
            }
        }
    }
}
