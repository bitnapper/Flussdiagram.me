//! Native geodetic Way/Relation tunnel flags with reference view configuration.
use crate::branch_geometry::{node_map, Node};
use crate::main_path::{sum, SumMode};
use crate::proj_geod::Geod;
use crate::underground_runs::tagged;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{self, BufReader};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    role: Option<String>,
    reference: Option<i64>,
    valid: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Prepare {
    schema_version: u32,
    mode: String,
    kind: String,
    way_id: Option<i64>,
    relation_id: Option<i64>,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    minimum_km: f64,
    whitespace: String,
    sum_mode: SumMode,
    proj_library: String,
    proj_version: String,
    a: f64,
    f: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Classify {
    schema_version: u32,
    mode: String,
    component_lengths: Vec<Vec<f64>>,
    minimum_km: f64,
    sum_mode: SumMode,
}
#[derive(Serialize)]
struct Edge {
    nodes: [i64; 2],
    length_m: f64,
}
fn prepare(r: Prepare) -> Result<Value, String> {
    if r.schema_version != 31
        || r.mode != "prepare"
        || !matches!(r.kind.as_str(), "way" | "relation" | "branch")
        || !r.minimum_km.is_finite()
        || r.minimum_km < 0.0
    {
        return Err("invalid underground flag schema".into());
    }
    let geod = Geod::load(&r.proj_library, &r.proj_version, r.a, r.f)?;
    let nodes = node_map(r.nodes)?;
    let mut ways = HashMap::new();
    for w in r.ways {
        if ways.insert(w.id, w).is_some() {
            return Err("duplicate Way".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate relation".into());
        }
    }
    let mut way_flag = false;
    if r.kind != "relation" {
        let way = ways
            .get(&r.way_id.ok_or("missing flag Way")?)
            .ok_or("unknown flag Way")?;
        if tagged(&way.tags, &r.whitespace) {
            let known: Vec<_> = way.nodes.iter().filter_map(|n| nodes.get(n)).collect();
            let lengths = known
                .windows(2)
                .map(|w| geod.distance(w[0].lon, w[0].lat, w[1].lon, w[1].lat))
                .collect::<Result<Vec<_>, _>>()?;
            way_flag = sum(lengths.into_iter(), &r.sum_mode) / 1000. >= r.minimum_km;
        }
    }
    if way_flag || r.kind == "way" || r.relation_id.is_none() {
        return Ok(json!({"schema_version":1,"way_flag":way_flag,"edges":[]}));
    }
    let relation = relations
        .get(&r.relation_id.unwrap())
        .ok_or("unknown flag relation")?;
    let mut edges: Vec<Edge> = vec![];
    let mut lookup = HashMap::new();
    for m in &relation.members {
        if m.object_type.as_deref() != Some("way")
            || matches!(
                m.role.as_deref(),
                Some("side_stream" | "anabranch" | "tributary")
            )
        {
            continue;
        }
        if !m.valid {
            return Err("invalid tunnel member reference".into());
        }
        let Some(w) = m.reference.and_then(|id| ways.get(&id)) else {
            continue;
        };
        if !tagged(&w.tags, &r.whitespace) {
            continue;
        }
        for pair in w.nodes.windows(2) {
            let a = pair[0];
            let b = pair[1];
            if a == b {
                continue;
            }
            let (Some(na), Some(nb)) = (nodes.get(&a), nodes.get(&b)) else {
                continue;
            };
            let length_m = geod.distance(na.lon, na.lat, nb.lon, nb.lat)?;
            let key = (a.min(b), a.max(b));
            if let Some(&i) = lookup.get(&key) {
                let i: usize = i;
                if length_m < edges[i].length_m {
                    edges[i].length_m = length_m;
                }
            } else {
                lookup.insert(key, edges.len());
                edges.push(Edge {
                    nodes: [a, b],
                    length_m,
                });
            }
        }
    }
    Ok(json!({"schema_version":1,"way_flag":false,"edges":edges}))
}
fn classify(r: Classify) -> Result<Value, String> {
    if r.schema_version != 31
        || r.mode != "classify"
        || !r.minimum_km.is_finite()
        || r.minimum_km < 0.0
        || r.component_lengths
            .iter()
            .flatten()
            .any(|n| !n.is_finite() || *n < 0.0)
    {
        return Err("invalid component length contract".into());
    }
    let flag = r
        .component_lengths
        .into_iter()
        .any(|values| sum(values.into_iter(), &r.sum_mode) / 1000. >= r.minimum_km);
    Ok(json!({"schema_version":1,"flag":flag}))
}
pub fn run() -> Result<Value, String> {
    let value: Value =
        serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    match value.get("mode").and_then(Value::as_str) {
        Some("prepare") => prepare(serde_json::from_value(value).map_err(|e| e.to_string())?),
        Some("classify") => classify(serde_json::from_value(value).map_err(|e| e.to_string())?),
        _ => Err("invalid underground flag mode".into()),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn component_sum_uses_interpreter_contract() {
        let v = classify(Classify {
            schema_version: 31,
            mode: "classify".into(),
            component_lengths: vec![vec![100., 50.]],
            minimum_km: 0.15,
            sum_mode: SumMode::Plain,
        })
        .unwrap();
        assert_eq!(v["flag"], true);
    }
}
