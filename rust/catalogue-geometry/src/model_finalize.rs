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
struct ThroughBranch {
    kind: String,
    relation_id: Option<i64>,
    label: Option<String>,
    junction_node_id: i64,
    side: Option<String>,
    transfer_role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ThroughRequest {
    schema_version: u32,
    mode: String,
    source_node_id: i64,
    branches: Vec<ThroughBranch>,
}
fn through_source(r: ThroughRequest) -> Result<Value, String> {
    if r.schema_version != 35 || r.mode != "through-source" {
        return Err("invalid through-source schema".into());
    }
    let mut groups: BTreeMap<i64, Vec<usize>> = BTreeMap::new();
    for (i, b) in r.branches.iter().enumerate() {
        if b.junction_node_id != r.source_node_id
            || !truthy(&b.label)
            || !matches!(b.kind.as_str(), "tributary" | "distributary" | "transfer")
            || (b.kind == "transfer"
                && !matches!(b.transfer_role.as_deref(), Some("source" | "destination")))
        {
            continue;
        }
        if let Some(id) = b.relation_id {
            groups.entry(id).or_default().push(i);
        }
    }
    let mut candidates = Vec::new();
    for group in groups.values() {
        let (incoming, outgoing): (Vec<_>, Vec<_>) = group.iter().copied().partition(|&i| {
            let b = &r.branches[i];
            b.kind == "tributary"
                || (b.kind == "transfer" && b.transfer_role.as_deref() == Some("destination"))
        });
        if incoming.is_empty()
            || outgoing.is_empty()
            || group
                .iter()
                .any(|&i| r.branches[i].label != r.branches[group[0]].label)
        {
            continue;
        }
        let ins: BTreeSet<_> = incoming
            .iter()
            .map(|&i| r.branches[i].side.as_deref())
            .collect();
        let outs: BTreeSet<_> = outgoing
            .iter()
            .map(|&i| r.branches[i].side.as_deref())
            .collect();
        if ins.len() == 1
            && outs.len() == 1
            && ins.union(&outs).copied().collect::<BTreeSet<_>>()
                == BTreeSet::from([Some("left"), Some("right")])
        {
            candidates.push((outgoing[0], group.clone()));
        }
    }
    Ok(if candidates.len() == 1 {
        json!({"schema_version":1,"donor_index":candidates[0].0,"consumed_indices":candidates[0].1})
    } else {
        json!({"schema_version":1,"donor_index":null,"consumed_indices":[]})
    })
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
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PublicationBranch {
    kind: String,
    relation_id: Option<i64>,
    junction_node_id: i64,
    rejoin_node_id: Option<i64>,
    contact_ids: Vec<Value>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FilterRequest {
    schema_version: u32,
    mode: String,
    endpoints: [i64; 2],
    diagnostics: Vec<Value>,
    branches: Vec<PublicationBranch>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PruneBranch {
    way_id: i64,
    owner: usize,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PruneRequest {
    schema_version: u32,
    mode: String,
    consumed_way_ids: Vec<Value>,
    donor_owner: Option<usize>,
    branches: Vec<PruneBranch>,
}
fn filter(r: FilterRequest) -> Result<Value, String> {
    if r.schema_version != 35 || r.mode != "filter" {
        return Err("invalid publication filter schema".into());
    }
    let mut uncertain = Vec::new();
    for diagnostic in &r.diagnostics {
        let diagnostic = diagnostic
            .as_object()
            .ok_or("invalid publication diagnostic")?;
        if let Some(id) = diagnostic.get("relation_id") {
            uncertain.push(id);
        }
        if let Some(ids) = diagnostic.get("relation_ids") {
            uncertain.extend(ids.as_array().ok_or("invalid uncertain relation ids")?);
        }
    }
    if uncertain
        .iter()
        .any(|v| matches!(v, Value::Array(_) | Value::Object(_)))
    {
        return Err("unhashable uncertain relation id".into());
    }
    let [a, b] = r.endpoints;
    let keep: Vec<_> = r
        .branches
        .iter()
        .enumerate()
        .filter_map(|(index, branch)| {
            let parent = uncertain.iter().any(|value| match branch.relation_id {
                Some(id) => crate::transfer_donor::node_matches(Some(value), id),
                None => value.is_null(),
            });
            let ends = match branch.rejoin_node_id {
                Some(rejoin) => {
                    (branch.junction_node_id == a && rejoin == b)
                        || (branch.junction_node_id == b && rejoin == a)
                }
                None => false,
            };
            if branch.kind != "side_stream" || !parent || !ends {
                return Some(Ok(index));
            }
            if branch
                .contact_ids
                .iter()
                .any(|v| matches!(v, Value::Array(_) | Value::Object(_)))
            {
                return Some(Err("unhashable publication contact".to_string()));
            }
            let contacts = branch.contact_ids.iter().all(|v| {
                crate::transfer_donor::node_matches(Some(v), a)
                    || crate::transfer_donor::node_matches(Some(v), b)
            });
            if contacts {
                None
            } else {
                Some(Ok(index))
            }
        })
        .collect::<Result<Vec<_>, String>>()?;
    Ok(json!({"schema_version":1,"keep_indices":keep}))
}
fn prune(r: PruneRequest) -> Result<Value, String> {
    if r.schema_version != 35 || r.mode != "prune" {
        return Err("invalid consumed branch schema".into());
    }
    for (index, branch) in r.branches.iter().enumerate() {
        if branch.owner > index || r.branches[branch.owner].owner != branch.owner {
            return Err("invalid branch owner".into());
        }
    }
    if r.donor_owner
        .is_some_and(|owner| owner >= r.branches.len() || r.branches[owner].owner != owner)
    {
        return Err("invalid donor owner".into());
    }
    let keep: Vec<_> = r
        .branches
        .iter()
        .enumerate()
        .filter(|(_, b)| {
            !r.consumed_way_ids
                .iter()
                .any(|v| crate::transfer_donor::node_matches(Some(v), b.way_id))
                && Some(b.owner) != r.donor_owner
        })
        .map(|(i, _)| i)
        .collect();
    Ok(json!({"schema_version":1,"keep_indices":keep}))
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
    let v: Value = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    match v.get("mode").and_then(Value::as_str) {
        Some("through-source") => {
            through_source(serde_json::from_value(v).map_err(|e| e.to_string())?)
        }
        Some("donor") => donor(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("finalize") => build(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("filter") => filter(serde_json::from_value(v).map_err(|e| e.to_string())?),
        Some("prune") => prune(serde_json::from_value(v).map_err(|e| e.to_string())?),
        _ => Err("unknown model finalization mode".into()),
    }
}
