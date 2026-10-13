//! A unique full-length side network can supply a transfer source.
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufReader};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Receiver {
    object_type: String,
    osm_id: i64,
    name: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Connection {
    node_id: Option<Value>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Branch {
    kind: String,
    relation_id: Option<i64>,
    label: Option<String>,
    junction_node_id: i64,
    rejoin_node_id: Option<i64>,
    way_ids: Vec<i64>,
    path_node_ids: Vec<i64>,
    connections: Vec<Connection>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    source_node_id: i64,
    mouth_node_id: i64,
    river_name: String,
    mouth_receiver: Option<Receiver>,
    branches: Vec<Branch>,
}
pub(crate) fn node_matches(value: Option<&Value>, id: i64) -> bool {
    match value {
        Some(Value::Number(n)) => {
            if let Some(integer) = n.as_i64() {
                integer == id
            } else {
                n.as_f64().is_some_and(|f| {
                    f >= i64::MIN as f64
                        && f < -(i64::MIN as f64)
                        && f.fract() == 0.0
                        && f as i64 == id
                })
            }
        }
        Some(Value::Bool(b)) => i64::from(*b) == id,
        _ => false,
    }
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 23 {
        return Err("unsupported transfer donor schema_version".into());
    }
    if r.branches
        .iter()
        .flat_map(|b| &b.connections)
        .any(|c| matches!(c.node_id, Some(Value::Array(_) | Value::Object(_))))
    {
        return Err("connection node IDs must be JSON scalars".into());
    }
    let mut candidates = Vec::new();
    if let Some(receiver) = r
        .mouth_receiver
        .filter(|m| m.object_type == "way" && m.name.as_ref().is_some_and(|n| !n.is_empty()))
    {
        if r.source_node_id != r.mouth_node_id {
            for (i, b) in r.branches.iter().enumerate() {
                let Some(label) = b.label.as_deref().filter(|s| !s.is_empty()) else {
                    continue;
                };
                if b.kind != "side_stream"
                    || b.relation_id.is_none()
                    || label == r.river_name
                    || Some(label) == receiver.name.as_deref()
                    || b.junction_node_id != r.mouth_node_id
                    || b.rejoin_node_id != Some(r.source_node_id)
                    || !b.way_ids.contains(&receiver.osm_id)
                    || b.path_node_ids.is_empty()
                {
                    continue;
                }
                let first = b.path_node_ids[0];
                let last = *b.path_node_ids.last().unwrap();
                if !((first == r.source_node_id && last == r.mouth_node_id)
                    || (first == r.mouth_node_id && last == r.source_node_id))
                {
                    continue;
                }
                let outlet = b.connections.iter().any(|c| {
                    c.role.as_deref() == Some("outlet")
                        && node_matches(c.node_id.as_ref(), r.source_node_id)
                });
                let inlet = b.connections.iter().any(|c| {
                    c.role.as_deref() == Some("inlet")
                        && node_matches(c.node_id.as_ref(), r.mouth_node_id)
                });
                if outlet && inlet {
                    candidates.push(i);
                }
            }
        }
    }
    let donor = if candidates.len() == 1 {
        Some(candidates[0])
    } else {
        None
    };
    Ok(json!({"schema_version":1,"candidate_indices":candidates,"donor_index":donor}))
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin().lock()))
        .map_err(|e| format!("invalid transfer donor request: {e}"))?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn numeric_connection_ids_keep_python_equality() {
        assert!(node_matches(Some(&json!(1.0)), 1));
        assert!(node_matches(Some(&json!(true)), 1));
        assert!(!node_matches(Some(&json!("1")), 1));
        assert!(!node_matches(Some(&json!(9223372036854775808.0)), i64::MAX));
    }
}
