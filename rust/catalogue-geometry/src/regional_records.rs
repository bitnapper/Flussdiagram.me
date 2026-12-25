//! Bounded adapter records and conservative standing-water publication candidates.
use crate::{pbf, raw};
use serde_json::{json, Value};
use std::collections::HashSet;

pub(super) fn records(
    data: &pbf::Imported,
    nodes: Vec<i64>,
    ways: Vec<i64>,
    relations: Vec<i64>,
    preserve_tag_order: bool,
) -> Result<Value, String> {
    export_records(data, nodes, ways, relations, preserve_tag_order, true)
}

pub(super) fn provenance_records(
    data: &pbf::Imported,
    ways: Vec<i64>,
    relations: Vec<i64>,
    preserve_tag_order: bool,
) -> Result<Value, String> {
    export_records(data, Vec::new(), ways, relations, preserve_tag_order, false)
}

fn export_records(
    data: &pbf::Imported,
    nodes: Vec<i64>,
    ways: Vec<i64>,
    relations: Vec<i64>,
    preserve_tag_order: bool,
    topology: bool,
) -> Result<Value, String> {
    let orders = if preserve_tag_order {
        Some(
            data.tag_orders
                .as_ref()
                .ok_or("PBF tag-key order unavailable for this dataset")?,
        )
    } else {
        None
    };
    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for id in nodes {
        if !seen.insert(id) {
            return Err("duplicate exported node ID".into());
        }
        let n = data.nodes.get(&id).ok_or("unknown exported node")?;
        let tags = data.node_tags.get(&id).cloned().unwrap_or_default();
        let mut record = json!({"type":"node","id":id,"lon":n.lon,"lat":n.lat,"tags":tags});
        if let Some(orders) = orders {
            if let Some(keys) = orders.nodes.get(&id) {
                record["tag_keys"] = json!(keys);
            }
        }
        out.push(record);
    }
    seen.clear();
    for id in ways {
        if !seen.insert(id) {
            return Err("duplicate exported way ID".into());
        }
        let w = data.ways.get(&id).ok_or("unknown exported way")?;
        let nodes = if topology { json!(w.nodes) } else { json!([]) };
        let mut record = json!({"type":"way","id":id,"nodes":nodes,"tags":w.tags});
        if let Some(orders) = orders {
            if let Some(keys) = orders.ways.get(&id) {
                record["tag_keys"] = json!(keys);
            }
        }
        out.push(record);
    }
    seen.clear();
    for id in relations {
        if !seen.insert(id) {
            return Err("duplicate exported relation ID".into());
        }
        let r = data.relations.get(&id).ok_or("unknown exported relation")?;
        let members = if topology {
            json!(r.members)
        } else {
            json!([])
        };
        let mut record = json!({"type":"relation","id":id,"members":members,"tags":r.tags});
        if let Some(orders) = orders {
            if let Some(keys) = orders.relations.get(&id) {
                record["tag_keys"] = json!(keys);
            }
        }
        out.push(record);
    }
    Ok(json!({"elements":out}))
}
pub(super) fn standing(tags: &raw::Tags) -> bool {
    if matches!(raw::tag(tags, "waterway"), "riverbank" | "fairway")
        || raw::marine(raw::tag(tags, "natural"), raw::tag(tags, "water"))
        || raw::tag(tags, "natural") != "water" && raw::tag(tags, "landuse") != "reservoir"
    {
        return false;
    }
    let water = raw::tag(tags, "water");
    let kind = if !water.is_empty() {
        water
    } else if raw::tag(tags, "landuse") == "reservoir" {
        "reservoir"
    } else {
        "water"
    };
    matches!(kind, "lake" | "pond" | "reservoir" | "basin" | "water")
}
fn nearby(data: &pbf::Imported, ways: &[i64], bounds: &[[f64; 4]]) -> bool {
    if ways.is_empty() || ways.iter().any(|id| !data.ways.contains_key(id)) {
        return false;
    }
    let mut bbox: Option<[f64; 4]> = None;
    let mut nonfinite = false;
    for id in ways.iter().flat_map(|id| &data.ways[id].nodes) {
        let Some(n) = data.nodes.get(id) else {
            return false;
        };
        nonfinite |= !n.lon.is_finite() || !n.lat.is_finite();
        bbox = Some(match bbox {
            None => [n.lon, n.lat, n.lon, n.lat],
            Some(b) => [
                b[0].min(n.lon),
                b[1].min(n.lat),
                b[2].max(n.lon),
                b[3].max(n.lat),
            ],
        });
    }
    // Nonfinite complete candidates produce findings before the spatial filter.
    nonfinite
        || bbox.is_some_and(|b| {
            bounds
                .iter()
                .any(|a| b[0] <= a[2] && b[2] >= a[0] && b[1] <= a[3] && b[3] >= a[1])
        })
}
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct PublicationFile {
    river_id: String,
    input_path: std::path::PathBuf,
}

pub(super) fn publication_files(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: Vec<[f64; 4]>,
    files: Value,
    limit: u64,
) -> Result<Value, String> {
    serde_json::to_value(publication_selection_files(
        data, river_ways, bounds, files, limit,
    )?)
    .map_err(|e| e.to_string())
}
#[derive(serde::Serialize)]
pub(super) struct PublicationSelection {
    pub(super) node_ids: Vec<i64>,
    pub(super) way_ids: Vec<i64>,
    pub(super) relation_ids: Vec<i64>,
}
pub(super) fn publication_selection_files(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: Vec<[f64; 4]>,
    files: Value,
    limit: u64,
) -> Result<PublicationSelection, String> {
    if limit == 0 || limit == u64::MAX {
        return Err("invalid publication file limit".into());
    }
    let files: Vec<PublicationFile> = serde_json::from_value(files).map_err(|e| e.to_string())?;
    let mut nodes = std::collections::BTreeSet::new();
    for file in files {
        nodes.extend(crate::area_json::publication_main_nodes(
            &file.input_path,
            limit,
            &file.river_id,
        )?);
    }
    publication_selection(data, river_ways, bounds, nodes.into_iter().collect())
}

pub(super) fn publication_selection(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: Vec<[f64; 4]>,
    extra_nodes: Vec<i64>,
) -> Result<PublicationSelection, String> {
    select_objects(data, river_ways, &bounds, Some(extra_nodes))
}

pub(super) fn waterbody_selection(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: &[[f64; 4]],
) -> Result<PublicationSelection, String> {
    select_objects(data, river_ways, bounds, None)
}

fn select_objects(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: &[[f64; 4]],
    extra_nodes: Option<Vec<i64>>,
) -> Result<PublicationSelection, String> {
    if bounds
        .iter()
        .any(|b| b.iter().any(|n| !n.is_finite()) || b[0] > b[2] || b[1] > b[3])
    {
        return Err("invalid publication bounds".into());
    }
    let order = data
        .order
        .as_ref()
        .ok_or("missing retained dataset order")?;
    let mut ways: HashSet<i64> = river_ways
        .into_iter()
        .filter(|id| data.ways.contains_key(id))
        .collect();
    let mut rels = HashSet::new();
    let mut members = HashSet::new();
    for id in &order.relations {
        let r = &data.relations[id];
        if !standing(&r.tags) || raw::tag(&r.tags, "type") != "multipolygon" {
            continue;
        }
        // Keep all candidate relation metadata to preserve suppression of member Ways,
        // even when the relation is incomplete or outside all river envelopes.
        rels.insert(*id);
        let ids: Vec<_> = r
            .members
            .iter()
            .filter(|m| m.kind == "way")
            .filter_map(|m| m.r#ref)
            .collect();
        members.extend(ids.iter().copied());
        if nearby(data, &ids, bounds) {
            ways.extend(ids);
        }
    }
    for id in &order.ways {
        let w = &data.ways[id];
        if standing(&w.tags)
            && !members.contains(id)
            && w.nodes.len() >= 4
            && w.nodes.first() == w.nodes.last()
            && nearby(data, &[*id], bounds)
        {
            ways.insert(*id);
        }
    }
    let node_ids = if let Some(extra_nodes) = extra_nodes {
        let nodes: HashSet<_> = ways
            .iter()
            .flat_map(|id| data.ways[id].nodes.iter().copied())
            .chain(extra_nodes)
            .collect();
        order
            .nodes
            .iter()
            .filter(|id| nodes.contains(id))
            .copied()
            .collect()
    } else {
        Vec::new()
    };
    Ok(PublicationSelection {
        node_ids,
        way_ids: order
            .ways
            .iter()
            .filter(|id| ways.contains(id))
            .copied()
            .collect(),
        relation_ids: order
            .relations
            .iter()
            .filter(|id| rels.contains(id))
            .copied()
            .collect(),
    })
}

pub(super) fn publication(
    data: &pbf::Imported,
    river_ways: Vec<i64>,
    bounds: Vec<[f64; 4]>,
    extra_nodes: Vec<i64>,
) -> Result<Value, String> {
    serde_json::to_value(publication_selection(
        data,
        river_ways,
        bounds,
        extra_nodes,
    )?)
    .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retained_waterbodies_skip_the_regional_node_list() {
        let data = serde_json::from_value::<crate::dataset_input::Input>(serde_json::json!({
            "schema_version":82,"casefold":{},"whitespace":" ","relations":[],
            "nodes":[{"id":2,"lon":1,"lat":0,"tags":{}},{"id":1,"lon":0,"lat":0,"tags":{}},
                     {"id":3,"lon":0,"lat":1,"tags":{}}],
            "ways":[{"id":7,"nodes":[1,2],"tags":{"waterway":"river"}},
                    {"id":8,"nodes":[1,2,3,1],"tags":{"natural":"water","water":"lake"}}]
        }))
        .unwrap()
        .read()
        .unwrap();
        let bounds = vec![[0., 0., 1., 1.]];
        let full = publication_selection(&data, vec![7], bounds.clone(), vec![]).unwrap();
        let retained = waterbody_selection(&data, vec![7], &bounds).unwrap();
        assert_eq!(full.node_ids, [2, 1, 3]);
        assert!(retained.node_ids.is_empty());
        assert_eq!(retained.way_ids, [7, 8]);
        assert_eq!(retained.way_ids, full.way_ids);
    }

    #[test]
    fn marine_areas_and_fairways_are_not_standing_water_catalogue_entries() {
        for water in ["sea", "ocean"] {
            assert!(!standing(&raw::Tags::from([
                ("natural".into(), "water".into()),
                ("water".into(), water.into())
            ])));
        }
        assert!(!standing(&raw::Tags::from([
            ("natural".into(), "water".into()),
            ("waterway".into(), "fairway".into())
        ])));
        assert!(standing(&raw::Tags::from([
            ("natural".into(), "water".into()),
            ("water".into(), "lake".into())
        ])));
    }
}
