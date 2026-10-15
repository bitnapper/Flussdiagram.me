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
    known: &HashMap<String, HashSet<i64>>,
    kind: Option<&str>,
    id: Option<i64>,
    role: &str,
) {
    if let (Some(kind), Some(id)) = (kind, id) {
        if known.get(kind).is_some_and(|ids| ids.contains(&id)) {
            records
                .entry((kind.into(), id))
                .or_default()
                .insert(role.into());
        }
    }
}
fn build(r: Request) -> Result<Value, String> {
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
        json!({"schema_version":1,"objects":records.into_iter().map(|((kind,id),roles)|json!({"object_type":kind,"osm_id":id,"roles":roles})).collect::<Vec<_>>()}),
    )
}
pub fn run() -> Result<Value, String> {
    let request = serde_json::from_reader(std::io::stdin()).map_err(|e| e.to_string())?;
    build(request)
}
