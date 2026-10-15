//! Branch kind, local side and first/last directed main-stem contacts.
use crate::branch_geometry::{node_map, side, Node};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{self, BufReader};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Index {
    node: i64,
    index: i64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Distance {
    node: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: String,
    node_ids: Vec<i64>,
    main_nodes: Vec<i64>,
    main_index: Vec<Index>,
    distances: Vec<Distance>,
    nodes: Vec<Node>,
    path: Vec<i64>,
    junction: Option<i64>,
}
pub(crate) type Classification = (&'static str, i64, Option<i64>);
pub(crate) fn classify(
    node_ids: &[i64],
    main: &HashSet<i64>,
    index: &HashMap<i64, i64>,
) -> Result<Option<Classification>, String> {
    let mut seen = HashSet::new();
    let mut hits: Vec<_> = node_ids
        .iter()
        .filter(|n| main.contains(n) && seen.insert(**n))
        .copied()
        .collect();
    if hits.is_empty() {
        return Ok(None);
    }
    if hits.len() >= 2 {
        if hits.iter().any(|n| !index.contains_key(n)) {
            return Err("missing main index".into());
        }
        hits.sort_by_key(|n| index[n]);
        return Ok(Some(("side_stream", hits[0], Some(*hits.last().unwrap()))));
    }
    let j = hits[0];
    let i = node_ids.iter().position(|n| *n == j).unwrap();
    let kind = if i == node_ids.len() - 1 {
        "tributary"
    } else if i == 0 || node_ids.len() - i > i {
        "distributary"
    } else {
        "tributary"
    };
    Ok(Some((kind, j, None)))
}
pub(crate) fn connections(
    node_ids: &[i64],
    main: &HashSet<i64>,
    distances: &HashMap<i64, f64>,
) -> Result<Value, String> {
    let mut seen = HashSet::new();
    let hits: Vec<_> = node_ids
        .iter()
        .filter(|n| main.contains(n) && seen.insert(**n))
        .copied()
        .collect();
    if hits.len() < 2 {
        return Ok(json!([]));
    }
    let outlet = hits[0];
    let inlet = *hits.last().unwrap();
    let out_km = distances.get(&outlet).ok_or("missing outlet distance")? / 1000.;
    let in_km = distances.get(&inlet).ok_or("missing inlet distance")? / 1000.;
    let out = json!({"node_id":outlet,"km":out_km,"role":"outlet"});
    let input = json!({"node_id":inlet,"km":in_km,"role":"inlet"});
    Ok(if out_km < in_km {
        json!([out, input])
    } else {
        json!([input, out])
    })
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 26 {
        return Err("invalid branch topology schema".into());
    }
    let main: HashSet<_> = r.main_nodes.iter().copied().collect();
    if main.len() != r.main_nodes.len() {
        return Err("duplicate main node".into());
    }
    let result = match r.mode.as_str() {
        "classify" => {
            let mut index = HashMap::new();
            for i in r.main_index {
                if index.insert(i.node, i.index).is_some() {
                    return Err("duplicate main index".into());
                }
            }
            json!(classify(&r.node_ids, &main, &index)?)
        }
        "side" => json!(side(
            &node_map(r.nodes)?,
            &r.path,
            r.junction.ok_or("missing junction")?,
            &r.node_ids,
            &main
        )?),
        "connections" => {
            let mut distances = HashMap::new();
            for d in r.distances {
                if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
                    return Err("invalid distance".into());
                }
            }
            connections(&r.node_ids, &main, &distances)?
        }
        _ => return Err("invalid branch topology mode".into()),
    };
    Ok(json!({"schema_version":1,"result":result}))
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn singleton_is_tributary_and_tied_roles_sort() {
        let base = json!({"schema_version":26,"mode":"classify","node_ids":[1],"main_nodes":[1],"main_index":[],"distances":[],"nodes":[],"path":[],"junction":null});
        assert_eq!(
            build(serde_json::from_value(base.clone()).unwrap()).unwrap()["result"],
            json!(["tributary", 1, null])
        );
        let mut conn = base;
        conn["mode"] = json!("connections");
        conn["main_nodes"] = json!([1, 2]);
        conn["node_ids"] = json!([1, 2]);
        conn["distances"] = json!([{"node":1,"distance_m":0.},{"node":2,"distance_m":0.}]);
        assert_eq!(
            build(serde_json::from_value(conn).unwrap()).unwrap()["result"][0]["role"],
            "inlet"
        );
    }
}
