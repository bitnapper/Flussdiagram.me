//! Select the downstream passage boundary for each dam, preserving stable ties.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{self, BufReader};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    kind: String,
    matched_node_ids: Vec<i64>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Passage {
    object_type: String,
    osm_id: i64,
    downstream_node_id: i64,
    downstream_km: f64,
    upstream_km: f64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    events: Vec<Event>,
    passages: Vec<Passage>,
}

#[derive(Serialize)]
struct Update {
    event_index: usize,
    passage_index: usize,
}

fn build(request: Request) -> Result<Value, String> {
    if request.schema_version != 16 {
        return Err("unsupported dam boundaries schema_version".into());
    }
    let mut boundaries: HashMap<i64, Vec<usize>> = HashMap::new();
    for (index, passage) in request.passages.iter().enumerate() {
        if !["way", "relation"].contains(&passage.object_type.as_str())
            || !passage.downstream_km.is_finite()
            || !passage.upstream_km.is_finite()
            || passage.downstream_km > passage.upstream_km
            || !(passage.upstream_km - passage.downstream_km).is_finite()
        {
            return Err("invalid dam boundary passage".into());
        }
        boundaries
            .entry(passage.downstream_node_id)
            .or_default()
            .push(index);
    }
    let mut updates = Vec::new();
    for (event_index, event) in request.events.iter().enumerate() {
        if event.kind != "dam" {
            continue;
        }
        let mut best: Option<usize> = None;
        for node_id in &event.matched_node_ids {
            for &index in boundaries.get(node_id).into_iter().flatten() {
                let candidate = &request.passages[index];
                let key = (
                    candidate.upstream_km - candidate.downstream_km,
                    &candidate.object_type,
                    candidate.osm_id,
                );
                if best.is_none_or(|old_index| {
                    let old = &request.passages[old_index];
                    key < (
                        old.upstream_km - old.downstream_km,
                        &old.object_type,
                        old.osm_id,
                    )
                }) {
                    best = Some(index);
                }
            }
        }
        if let Some(passage_index) = best {
            updates.push(Update {
                event_index,
                passage_index,
            });
        }
    }
    Ok(json!({"schema_version": 1, "updates": updates}))
}

pub fn run() -> Result<Value, String> {
    let request = serde_json::from_reader(BufReader::new(io::stdin().lock()))
        .map_err(|error| format!("invalid dam boundaries request: {error}"))?;
    build(request)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stable_ties_follow_event_node_order_then_passage_order() {
        let request = serde_json::from_value(json!({
            "schema_version": 16,
            "events": [
                {"kind": "dam", "matched_node_ids": [2, 1, 2]},
                {"kind": "weir", "matched_node_ids": [2]},
                {"kind": "dam", "matched_node_ids": [99]}
            ],
            "passages": [
                {"object_type": "way", "osm_id": 7, "downstream_node_id": 1,
                 "downstream_km": 0.0, "upstream_km": 2.0},
                {"object_type": "way", "osm_id": 7, "downstream_node_id": 2,
                 "downstream_km": 5.0, "upstream_km": 7.0}
            ]
        }))
        .unwrap();
        assert_eq!(
            build(request).unwrap(),
            json!({
                "schema_version": 1,
                "updates": [{"event_index": 0, "passage_index": 1}]
            })
        );
    }

    #[test]
    fn rejects_invalid_passages_and_schema() {
        for (schema, object_type, lower, upper) in [
            (15, "way", 0.0, 1.0),
            (16, "node", 0.0, 1.0),
            (16, "way", 2.0, 1.0),
            (16, "way", -f64::MAX, f64::MAX),
            (16, "way", f64::NAN, 1.0),
        ] {
            let request = Request {
                schema_version: schema,
                events: vec![],
                passages: vec![Passage {
                    object_type: object_type.into(),
                    osm_id: 1,
                    downstream_node_id: 1,
                    downstream_km: lower,
                    upstream_km: upper,
                }],
            };
            assert!(build(request).is_err());
        }
    }
}
