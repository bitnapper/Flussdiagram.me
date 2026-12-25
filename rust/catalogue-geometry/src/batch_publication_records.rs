//! Export only publication dependencies while the completed model's subset is alive.
use crate::{pbf, regional_records::PublicationSelection};
use serde_json::{json, Value};
use std::collections::HashSet;

pub(crate) fn write(
    data: &pbf::Imported,
    graph: &Value,
    model: &Value,
    river_id: &str,
    path: std::path::PathBuf,
    limit: u64,
) -> Result<Value, String> {
    let selected = selection(data, graph, model, river_id)?;
    crate::regional_publication_file::write_selected(data, selected, path, limit)
}

fn selection(
    data: &pbf::Imported,
    graph: &Value,
    model: &Value,
    river_id: &str,
) -> Result<PublicationSelection, String> {
    let order = data
        .order
        .as_ref()
        .ok_or("missing publication dataset order")?;
    let (mut nodes, mut ways) = geometry_ids(data, model, river_id)?;
    let relations: Vec<_> = order
        .relations
        .iter()
        .map(|id| {
            let relation = &data.relations[id];
            json!({"osm_id": id, "wikidata_id": relation.tags.get("wikidata")})
        })
        .collect();
    let plan = crate::osm_metadata::build_retained_plan(
        json!({"relations": relations}),
        graph,
        model,
        river_id,
    )?;
    for object in plan["objects"]
        .as_array()
        .ok_or("invalid publication metadata plan")?
    {
        let id = object["osm_id"]
            .as_i64()
            .ok_or("invalid metadata object ID")?;
        match object["object_type"].as_str() {
            Some("node") => {
                nodes.insert(id);
            }
            Some("way") => {
                ways.insert(id);
            }
            Some("relation") => (), // Keep every original relation identity below.
            _ => return Err("invalid metadata object type".into()),
        }
    }
    // Retain all Relations: main-relation identities and recursive geometry use
    // their complete original tags/member order, including missing references.
    Ok(PublicationSelection {
        node_ids: order
            .nodes
            .iter()
            .copied()
            .filter(|id| nodes.contains(id))
            .collect(),
        way_ids: order
            .ways
            .iter()
            .copied()
            .filter(|id| ways.contains(id))
            .collect(),
        relation_ids: order.relations.clone(),
    })
}

pub(crate) fn geometry_ids(
    data: &pbf::Imported,
    model: &Value,
    river_id: &str,
) -> Result<(HashSet<i64>, HashSet<i64>), String> {
    let roots = crate::river_geojson::retained_roots(model, river_id)?;
    let ids = |field: &str| -> Result<HashSet<i64>, String> {
        roots[field]
            .as_array()
            .ok_or("invalid publication roots")?
            .iter()
            .map(|v| {
                v.as_i64()
                    .ok_or_else(|| "invalid publication root ID".into())
            })
            .collect()
    };
    let mut nodes = ids("node_ids")?;
    let mut ways = ids("way_ids")?;
    let mut pending: Vec<_> = ids("relation_ids")?.into_iter().collect();
    let mut seen = HashSet::new();
    while let Some(id) = pending.pop() {
        if !seen.insert(id) {
            continue;
        }
        if let Some(relation) = data.relations.get(&id) {
            for member in &relation.members {
                if let Some(id) = member.r#ref {
                    match member.kind.as_str() {
                        "way" => {
                            ways.insert(id);
                        }
                        "relation" => pending.push(id),
                        _ => (),
                    }
                }
            }
        }
    }
    // Geometry closure first: metadata-only Ways need tags, not extra coordinates.
    for id in &ways {
        if let Some(way) = data.ways.get(id) {
            nodes.extend(&way.nodes);
        }
    }
    Ok((nodes, ways))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{raw, Node};

    #[test]
    fn cycles_missing_refs_metadata_only_ways_and_original_order() {
        let data = pbf::Imported {
            nodes: [1, 2, 3, 4, 5, 6, 99]
                .into_iter()
                .map(|id| {
                    (
                        id,
                        Node {
                            id,
                            lon: id as f64,
                            lat: 1.0,
                        },
                    )
                })
                .collect(),
            ways: [
                (10, vec![1, 2]),
                (11, vec![3, 999, 4]),
                (12, vec![5, 6]),
                (99, vec![99]),
            ]
            .into_iter()
            .map(|(id, nodes)| {
                (
                    id,
                    raw::RawWay {
                        id,
                        nodes: nodes.into(),
                        tags: crate::raw::Tags::new().into(),
                        name_key: Default::default(),
                    },
                )
            })
            .collect(),
            relations: [
                (20, vec![("relation", 21), ("relation", 22), ("way", 777)]),
                (21, vec![("relation", 20), ("way", 11)]),
                (29, vec![]),
                (30, vec![]),
            ]
            .into_iter()
            .map(|(id, members)| {
                (
                    id,
                    raw::Relation {
                        id,
                        tags: if id == 30 {
                            crate::raw::Tags::from([("wikidata".into(), "QTEST".into())])
                        } else {
                            crate::raw::Tags::new()
                        },
                        members: members
                            .into_iter()
                            .map(|(kind, id)| raw::Member {
                                kind: kind.into(),
                                r#ref: Some(id),
                                role: None,
                            })
                            .collect(),
                    },
                )
            })
            .collect(),
            node_tags: Default::default(),
            tag_orders: None,
            order: Some(pbf::DatasetOrder {
                all_nodes_unordered: false,
                nodes: vec![99, 4, 1, 3, 2, 5, 6],
                ways: vec![99, 12, 11, 10],
                relations: vec![29, 21, 20, 30],
            }),
        };
        let model = json!({"name":"River", "main_path":[1,2], "source_node_id":2,
            "mouth_node_id":1, "main_length_km":1.0,
            "events":[{"object_type":"node","osm_id":1,"node_id":1,"kind":"weir","label":null,
                "boundary_object_type":"way","boundary_osm_id":12}],
            "branches":[],"passages":[{"object_type":"relation","osm_id":20,"kind":"pond","label":"Pond"}],
            "mouth_receiver":null,"source_waterbody":null,"source_donor":null,"source_branches":[]});
        let selected = selection(&data, &json!({"main_way_ids":[10]}), &model, "QTEST").unwrap();
        assert_eq!(selected.node_ids, vec![4, 1, 3, 2]);
        assert_eq!(selected.way_ids, vec![12, 11, 10]);
        assert_eq!(selected.relation_ids, vec![29, 21, 20, 30]);
    }
}
