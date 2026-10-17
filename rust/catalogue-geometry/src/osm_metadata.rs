//! Collect only the exact public-view references and their sorted roles.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Ref {
    object_type: Option<String>,
    osm_id: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    object_type: Option<String>,
    osm_id: Option<i64>,
    node_id: Option<i64>,
    boundary_object_type: Option<String>,
    boundary_osm_id: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Branch {
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    junction_node_id: i64,
    side_events: Vec<Ref>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SourceBranch {
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    osm_id: i64,
    wikidata_id: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Model {
    wikidata_id: String,
    mouth_node_id: i64,
    source_node_id: i64,
    events: Vec<Event>,
    branches: Vec<Branch>,
    passages: Vec<Ref>,
    mouth_receiver: Option<Ref>,
    source_waterbody: Option<Ref>,
    source_donor: Option<Ref>,
    source_branches: Vec<SourceBranch>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    known_objects: HashMap<String, Vec<i64>>,
    relations: Vec<Relation>,
    main_way_ids: Vec<i64>,
    model: Model,
}
fn add(
    records: &mut BTreeMap<(String, i64), BTreeSet<String>>,
    known: &Option<HashMap<String, HashSet<i64>>>,
    kind: Option<&str>,
    id: Option<i64>,
    role: &str,
) {
    if let (Some(kind), Some(id)) = (kind, id) {
        if matches!(kind, "node" | "way" | "relation")
            && known
                .as_ref()
                .is_none_or(|objects| objects.get(kind).is_some_and(|ids| ids.contains(&id)))
        {
            records
                .entry((kind.into(), id))
                .or_default()
                .insert(role.into());
        }
    }
}
fn build(r: Request) -> Result<Value, String> {
    build_roles(r, false)
}
fn build_roles(r: Request, plan: bool) -> Result<Value, String> {
    if r.schema_version != 43 {
        return Err("invalid OSM metadata schema".into());
    }
    if r.known_objects
        .keys()
        .any(|s| !matches!(s.as_str(), "node" | "way" | "relation"))
    {
        return Err("invalid metadata object collection".into());
    }
    let known = r
        .known_objects
        .into_iter()
        .map(|(t, ids)| {
            let set: HashSet<_> = ids.iter().copied().collect();
            if set.len() != ids.len() {
                Err("duplicate metadata object ID")
            } else {
                Ok((t, set))
            }
        })
        .collect::<Result<HashMap<_, _>, _>>()?;
    let known = if plan { None } else { Some(known) };
    let m = r.model;
    let mut records = BTreeMap::new();
    for id in r.main_way_ids {
        add(&mut records, &known, Some("way"), Some(id), "main");
    }
    for rel in r.relations {
        if rel.wikidata_id.as_deref() == Some(m.wikidata_id.as_str())
            || format!("R{}", rel.osm_id) == m.wikidata_id
        {
            add(
                &mut records,
                &known,
                Some("relation"),
                Some(rel.osm_id),
                "main",
            );
        }
    }
    add(
        &mut records,
        &known,
        Some("node"),
        Some(m.mouth_node_id),
        "main",
    );
    add(
        &mut records,
        &known,
        Some("node"),
        Some(m.source_node_id),
        "main",
    );
    for e in m.events {
        add(
            &mut records,
            &known,
            e.object_type.as_deref(),
            e.osm_id,
            "event",
        );
        add(&mut records, &known, Some("node"), e.node_id, "event");
        add(
            &mut records,
            &known,
            e.boundary_object_type.as_deref(),
            e.boundary_osm_id,
            "event_boundary",
        );
    }
    for b in m.branches {
        for id in std::iter::once(b.way_id).chain(b.way_ids) {
            add(&mut records, &known, Some("way"), Some(id), "branch");
        }
        add(
            &mut records,
            &known,
            Some("relation"),
            b.relation_id,
            "branch",
        );
        add(
            &mut records,
            &known,
            Some("node"),
            Some(b.junction_node_id),
            "branch_junction",
        );
        for e in b.side_events {
            add(
                &mut records,
                &known,
                e.object_type.as_deref(),
                e.osm_id,
                "side_event",
            );
        }
    }
    for p in m.passages {
        add(
            &mut records,
            &known,
            p.object_type.as_deref(),
            p.osm_id,
            "passage",
        );
    }
    for (role, object) in [
        ("mouth_receiver", m.mouth_receiver),
        ("source_waterbody", m.source_waterbody),
        ("source_donor", m.source_donor),
    ] {
        if let Some(o) = object {
            add(
                &mut records,
                &known,
                o.object_type.as_deref(),
                o.osm_id,
                role,
            );
        }
    }
    for b in m.source_branches {
        for id in std::iter::once(b.way_id).chain(b.way_ids) {
            add(&mut records, &known, Some("way"), Some(id), "source_branch");
        }
        add(
            &mut records,
            &known,
            Some("relation"),
            b.relation_id,
            "source_branch",
        );
    }
    Ok(
        json!({"schema_version":if plan {90} else {1},"objects":records.into_iter().map(|((kind,id),roles)|json!({"object_type":kind,"osm_id":id,"roles":roles})).collect::<Vec<_>>()}),
    )
}
// Keep the publication adapter's object availability and relation identities.
// All model references come from the caller-owned finished batch result.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DatasetRequest {
    known_objects: HashMap<String, Vec<i64>>,
    relations: Vec<Relation>,
}
pub(crate) fn build_retained(
    dataset: Value,
    graph: &Value,
    model: &Value,
    river_id: &str,
) -> Result<Value, String> {
    let dataset: DatasetRequest = serde_json::from_value(dataset).map_err(|e| e.to_string())?;
    project_retained(dataset, graph, model, river_id, false)
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PlanRequest {
    relations: Vec<Relation>,
}
pub(crate) fn build_retained_plan(
    dataset: Value,
    graph: &Value,
    model: &Value,
    river_id: &str,
) -> Result<Value, String> {
    let dataset: PlanRequest = serde_json::from_value(dataset).map_err(|e| e.to_string())?;
    project_retained(
        DatasetRequest {
            known_objects: HashMap::new(),
            relations: dataset.relations,
        },
        graph,
        model,
        river_id,
        true,
    )
}
fn project_retained(
    dataset: DatasetRequest,
    graph: &Value,
    model: &Value,
    river_id: &str,
    plan: bool,
) -> Result<Value, String> {
    fn project(value: &Value, fields: &[&str]) -> Value {
        Value::Object(
            fields
                .iter()
                .map(|key| ((*key).into(), value[*key].clone()))
                .collect(),
        )
    }
    fn records<T: serde::de::DeserializeOwned>(
        value: &Value,
        fields: &[&str],
    ) -> Result<Vec<T>, String> {
        value
            .as_array()
            .ok_or("invalid retained metadata records")?
            .iter()
            .map(|v| serde_json::from_value(project(v, fields)).map_err(|e| e.to_string()))
            .collect()
    }
    const REF: &[&str] = &["object_type", "osm_id"];
    let optional_ref = |field: &str| -> Result<Option<Ref>, String> {
        if model[field].is_null() {
            Ok(None)
        } else {
            serde_json::from_value(project(&model[field], REF))
                .map(Some)
                .map_err(|e| e.to_string())
        }
    };
    let branches = model["branches"]
        .as_array()
        .ok_or("invalid retained metadata branches")?
        .iter()
        .map(|v| {
            Ok(Branch {
                way_id: serde_json::from_value(v["way_id"].clone()).map_err(|e| e.to_string())?,
                way_ids: serde_json::from_value(v["way_ids"].clone()).map_err(|e| e.to_string())?,
                relation_id: serde_json::from_value(v["relation_id"].clone())
                    .map_err(|e| e.to_string())?,
                junction_node_id: serde_json::from_value(v["junction_node_id"].clone())
                    .map_err(|e| e.to_string())?,
                side_events: records(&v["side_events"], REF)?,
            })
        })
        .collect::<Result<Vec<_>, String>>()?;
    build_roles(
        Request {
            schema_version: 43,
            known_objects: dataset.known_objects,
            relations: dataset.relations,
            main_way_ids: serde_json::from_value(graph["main_way_ids"].clone())
                .map_err(|e| e.to_string())?,
            model: Model {
                wikidata_id: river_id.into(),
                mouth_node_id: serde_json::from_value(model["mouth_node_id"].clone())
                    .map_err(|e| e.to_string())?,
                source_node_id: serde_json::from_value(model["source_node_id"].clone())
                    .map_err(|e| e.to_string())?,
                events: records(
                    &model["events"],
                    &[
                        "object_type",
                        "osm_id",
                        "node_id",
                        "boundary_object_type",
                        "boundary_osm_id",
                    ],
                )?,
                branches,
                passages: records(&model["passages"], REF)?,
                mouth_receiver: optional_ref("mouth_receiver")?,
                source_waterbody: optional_ref("source_waterbody")?,
                source_donor: optional_ref("source_donor")?,
                source_branches: records(
                    &model["source_branches"],
                    &["way_id", "way_ids", "relation_id"],
                )?,
            },
        },
        plan,
    )
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn role_union_commutes_with_availability_for_all_small_subsets() {
        let request = json!({"schema_version":43,"known_objects":{},
            "relations":[{"osm_id":20,"wikidata_id":"Q1"}],"main_way_ids":[10,10,99],
            "model":{"wikidata_id":"Q1","mouth_node_id":1,"source_node_id":2,
                "events":[{"object_type":"way","osm_id":10,"node_id":1,"boundary_object_type":"relation","boundary_osm_id":21},
                          {"object_type":"unknown","osm_id":99,"node_id":null,"boundary_object_type":null,"boundary_osm_id":null}],
                "branches":[{"way_id":11,"way_ids":[10,11],"relation_id":21,"junction_node_id":2,"side_events":[{"object_type":"way","osm_id":11}]}],
                "passages":[{"object_type":"node","osm_id":2}],"mouth_receiver":null,
                "source_waterbody":{"object_type":"relation","osm_id":21},"source_donor":null,
                "source_branches":[{"way_id":10,"way_ids":[],"relation_id":20}]}});
        let plan = build_roles(serde_json::from_value(request.clone()).unwrap(), true).unwrap();
        assert_eq!(plan["schema_version"], 90);
        let universe = [
            ("node", 1),
            ("node", 2),
            ("way", 10),
            ("way", 11),
            ("relation", 20),
            ("relation", 21),
        ];
        for mask in 0..64 {
            let mut known = json!({"node":[],"way":[],"relation":[]});
            for (i, (kind, id)) in universe.iter().enumerate() {
                if mask & (1 << i) != 0 {
                    known[*kind].as_array_mut().unwrap().push(json!(id));
                }
            }
            let mut input = request.clone();
            input["known_objects"] = known.clone();
            let filtered: Vec<_> = plan["objects"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|o| {
                    known[o["object_type"].as_str().unwrap()]
                        .as_array()
                        .unwrap()
                        .contains(&o["osm_id"])
                })
                .cloned()
                .collect();
            let exact = build(serde_json::from_value(input).unwrap()).unwrap();
            assert_eq!(exact["objects"], json!(filtered), "mask {mask}");
        }
    }
}
