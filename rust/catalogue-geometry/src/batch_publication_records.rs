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
    let order = data
        .order
        .as_ref()
        .ok_or("missing publication dataset order")?;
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
    crate::regional_publication_file::write_selected(
        data,
        PublicationSelection {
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
        },
        path,
        limit,
    )
}
