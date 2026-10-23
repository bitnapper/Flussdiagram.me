//! Parent terminal descriptions after the separately proven returning context.
use crate::branch_geometry::{node_map, receiver_bank, side, Node};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Mouth,
    Source,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Parent {
    id: i64,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: Mode,
    path: Vec<i64>,
    route: Vec<i64>,
    parent: Parent,
    parent_way_ids: Vec<i64>,
    ways: Vec<Way>,
    nodes: Vec<Node>,
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 24 || r.path.is_empty() {
        return Err("invalid terminal context schema or path".into());
    }
    if r.parent_way_ids.windows(2).any(|w| w[0] >= w[1]) {
        return Err("parent way IDs must be sorted unique".into());
    }
    let nodes = node_map(r.nodes)?;
    let mut ways = HashMap::new();
    for w in r.ways {
        if ways.insert(w.id, w.nodes).is_some() {
            return Err("duplicate way".into());
        }
    }
    let receiving = r
        .parent_way_ids
        .iter()
        .find(|id| {
            ways.get(id).is_some_and(|w| {
                w.iter()
                    .position(|n| *n == r.path[0])
                    .is_some_and(|i| i + 1 < w.len())
            })
        })
        .copied();
    let (bank, flow) = if r.mode == Mode::Mouth {
        (
            match receiving {
                Some(id) => receiver_bank(
                    &nodes,
                    r.path[0],
                    *r.path.get(1).ok_or("missing upstream path node")?,
                    &ways[&id],
                )?,
                None => None,
            },
            None,
        )
    } else {
        (
            None,
            side(
                &nodes,
                &r.path,
                *r.path.last().unwrap(),
                &r.route,
                &r.path.iter().copied().collect::<HashSet<_>>(),
            )?,
        )
    };
    Ok(
        json!({"schema_version":1,"receiving_way_id":if r.mode==Mode::Mouth {receiving} else {None},"receiver":{
        "object_type":"relation","osm_id":r.parent.id,"name":r.parent.tags.get("name"),"kind":r.parent.tags.get("waterway"),
        "wikidata_id":r.parent.tags.get("wikidata"),"bank":bank,"flow_direction":flow,"connection_kind":null,"river_id":null}}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RetainedOptions {
    mode: Mode,
    path: Vec<i64>,
    route: Vec<i64>,
    parent: Parent,
    parent_way_ids: Vec<i64>,
}
/// Keep absent parent Ways and ordering identical to the model's JSON adapter.
pub(crate) fn retained(data: &crate::pbf::Imported, options: Value) -> Result<Value, String> {
    let options: RetainedOptions = serde_json::from_value(options).map_err(|e| e.to_string())?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    build(Request {
        schema_version: 24,
        mode: options.mode,
        path: options.path,
        route: options.route,
        parent: options.parent,
        ways: options
            .parent_way_ids
            .iter()
            .filter_map(|id| {
                data.ways.get(id).map(|w| Way {
                    id: *id,
                    nodes: w.nodes.clone(),
                })
            })
            .collect(),
        parent_way_ids: options.parent_way_ids,
        nodes: order
            .nodes
            .iter()
            .map(|id| {
                let n = &data.nodes[id];
                Node {
                    id: *id,
                    lon: n.lon,
                    lat: n.lat,
                }
            })
            .collect(),
    })
}

pub fn run() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn empty_tags_and_sorted_way_choice() {
        let r:Request=serde_json::from_value(json!({"schema_version":24,"mode":"mouth","path":[1,2],"route":[],"parent":{"id":8,"tags":{"name":"","waterway":"","wikidata":""}},"parent_way_ids":[3,4],"ways":[{"id":4,"nodes":[1,9]},{"id":3,"nodes":[1,1,9]}],"nodes":[]})).unwrap();
        let result = build(r).unwrap();
        assert_eq!(result["receiving_way_id"], 3);
        assert_eq!(result["receiver"]["name"], "");
        assert!(result["receiver"]["bank"].is_null());
    }
}
