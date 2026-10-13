//! Stable model assembly decisions; adapters retain original model objects.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DonorBranch {
    relation_id: Option<i64>,
    label: Option<String>,
    waterway_type: Option<String>,
    wikidata_id: Option<String>,
    side: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DonorRequest {
    schema_version: u32,
    mode: String,
    branch: DonorBranch,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Receiver {
    object_type: String,
    osm_id: i64,
    name: Option<String>,
    wikidata_id: Option<String>,
    river_id: Option<String>,
    connection_kind: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Branch {
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    river_id: Option<String>,
    wikidata_id: Option<String>,
    junction_km: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    km: f64,
    object_type: String,
    osm_id: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: String,
    donor: Option<Receiver>,
    mouth: Option<Receiver>,
    has_waterbody: bool,
    has_formation: bool,
    branches: Vec<Branch>,
    events: Vec<Event>,
    identities: BTreeMap<i64, Option<String>>,
}
fn truthy(v: &Option<String>) -> bool {
    v.as_ref().is_some_and(|s| !s.is_empty())
}
fn donor(r: DonorRequest) -> Result<Value, String> {
    if r.schema_version != 35 || r.mode != "donor" {
        return Err("unsupported model donor request".into());
    }
    let b = r.branch;
    let kind = b
        .waterway_type
        .filter(|s| !s.is_empty())
        .unwrap_or("river".into());
    let direction = b.side.filter(|s| s == "left" || s == "right");
    Ok(json!({"schema_version":1,"receiver":{
        "object_type":"relation","osm_id":b.relation_id,"name":b.label,
        "kind":kind,"bank":null,"wikidata_id":b.wikidata_id,
        "flow_direction":direction,"connection_kind":null,"river_id":null}}))
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 35 || r.mode != "finalize" {
        return Err("unsupported model finalization request".into());
    }
    if r.events.iter().any(|e| !e.km.is_finite())
        || r.branches.iter().any(|b| !b.junction_km.is_finite())
    {
        return Err("non-finite model station".into());
    }
    let source_kind = if let Some(d) = &r.donor {
        if d.connection_kind.as_deref() == Some("continuation") {
            "continuation"
        } else {
            "diversion"
        }
    } else if r.has_waterbody {
        "waterbody"
    } else if r.has_formation {
        "confluence"
    } else {
        "point"
    };
    let source_override = r.donor.as_ref().map(|d| {
        json!({
        "kind":source_kind,"object_type":d.object_type,"osm_id":d.osm_id,
        "name":d.name,"wikidata_id":d.wikidata_id,"subtype":null})
    });
    let mut event_order: Vec<_> = (0..r.events.len()).collect();
    event_order.sort_by(|&a, &b| {
        let (a, b) = (&r.events[a], &r.events[b]);
        a.km.partial_cmp(&b.km)
            .unwrap()
            .then_with(|| a.object_type.cmp(&b.object_type))
            .then_with(|| a.osm_id.unwrap_or(0).cmp(&b.osm_id.unwrap_or(0)))
    });
    let mut branch_order: Vec<_> = (0..r.branches.len()).collect();
    branch_order.sort_by(|&a, &b| {
        r.branches[a]
            .junction_km
            .partial_cmp(&r.branches[b].junction_km)
            .unwrap()
    });
    let mut updates = Vec::new();
    let mut mouth_update = Value::Null;
    if !r.identities.is_empty() {
        if let Some(m) = &r.mouth {
            if m.object_type == "way" && !truthy(&m.river_id) && !truthy(&m.wikidata_id) {
                mouth_update = json!({"river_id":r.identities.get(&m.osm_id).cloned().flatten()});
            }
        }
        for (index, b) in r.branches.iter().enumerate() {
            if truthy(&b.river_id) || truthy(&b.wikidata_id) || b.relation_id.is_some() {
                continue;
            }
            let ways = if b.way_ids.is_empty() {
                vec![b.way_id]
            } else {
                b.way_ids.clone()
            };
            let identities: BTreeSet<_> = ways
                .iter()
                .map(|w| r.identities.get(w).cloned().flatten())
                .collect();
            if identities.len() == 1 {
                if let Some(Some(id)) = identities.iter().next() {
                    updates.push(json!({"index":index,"river_id":id}));
                }
            }
        }
    }
    Ok(
        json!({"schema_version":1,"source_kind":source_kind,"source_override":source_override,
        "event_order":event_order,"branch_order":branch_order,"mouth_update":mouth_update,"branch_updates":updates}),
    )
}
pub fn run() -> Result<Value, String> {
    let v: Value = serde_json::from_reader(std::io::stdin()).map_err(|e| e.to_string())?;
    match v.get("mode").and_then(Value::as_str) {
        Some("donor") => donor(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("finalize") => build(serde_json::from_value(v).map_err(|e| e.to_string())?),
        _ => Err("unknown model finalization mode".into()),
    }
}
