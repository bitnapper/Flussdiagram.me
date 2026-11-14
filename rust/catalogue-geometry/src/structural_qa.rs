//! Cheap structural waterway findings, preserving reference order and messages.
use crate::raw::{self, Tags};
use serde::Deserialize;
use serde_json::{json, Value};
use std::borrow::Cow;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RawMember {
    kind: Option<String>,
    reference: Option<Value>,
    role: Option<String>,
}
struct Member {
    kind: Option<String>,
    reference: Option<i64>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation<'a> {
    id: i64,
    tags: Cow<'a, Tags>,
    members: Vec<RawMember>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way<'a> {
    key: i64,
    nodes: Cow<'a, [i64]>,
    tags: Cow<'a, Tags>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request<'a> {
    schema_version: u32,
    node_ids: Vec<i64>,
    relation_keys: Vec<i64>,
    ways: Vec<Way<'a>>,
    relations: Vec<Relation<'a>>,
    selected_ids: Option<HashSet<String>>,
}
fn finding(
    code: &str,
    message: String,
    severity: &str,
    river: &str,
    kind: Option<&str>,
    id: Option<i64>,
    details: Value,
) -> Value {
    json!({"code":code,"message":message,"severity":severity,"wikidata_id":river,"object_type":kind,"osm_id":id,"details":details})
}
fn ids(values: impl IntoIterator<Item = i64>) -> String {
    values
        .into_iter()
        .map(|i| i.to_string())
        .collect::<Vec<_>>()
        .join(", ")
}
fn role(m: &Member) -> &str {
    m.role.as_deref().unwrap_or("")
}
fn main_role(s: &str) -> bool {
    matches!(s, "" | "main_stream")
}
fn side_role(s: &str) -> bool {
    matches!(
        s,
        "side_stream" | "anabranch" | "tributary" | "distributary"
    )
}
fn river(r: &Relation) -> String {
    r.tags
        .get("wikidata")
        .filter(|s| !s.is_empty())
        .cloned()
        .unwrap_or_else(|| format!("R{}", r.id))
}
fn fgkz_codes(tags: &Tags) -> BTreeSet<&str> {
    raw::tag(tags, "ref:fgkz")
        .split(';')
        .map(str::trim)
        .filter(|code| !code.is_empty())
        .collect()
}
type WayEndpoints<'a> = HashMap<(&'a str, i64), Vec<(i64, bool)>>;

fn continuation_ways<'a>(
    ways: &'a [Way<'_>],
    waterway_relations: &[&Relation<'_>],
    names: &HashSet<&str>,
) -> WayEndpoints<'a> {
    if names.is_empty() {
        return HashMap::new();
    }
    let members: HashSet<_> = waterway_relations
        .iter()
        .flat_map(|rel| &rel.members)
        .filter(|m| m.kind.as_deref() == Some("way"))
        .filter_map(|m| m.reference.as_ref().and_then(Value::as_i64))
        .collect();
    let mut endpoints = WayEndpoints::new();
    for way in ways {
        let name = raw::tag(&way.tags, "name").trim();
        if !names.contains(name) || members.contains(&way.key)
            || !raw::catalogue(raw::tag(&way.tags, "waterway"))
        {
            continue;
        }
        if let (Some(&start), Some(&end)) = (way.nodes.first(), way.nodes.last()) {
            if start != end {
                endpoints.entry((name, start)).or_default().push((way.key, true));
                endpoints.entry((name, end)).or_default().push((way.key, false));
            }
        }
    }
    endpoints
}

fn continuation_findings(
    ways: &HashMap<i64, &Way<'_>>,
    nodes: &HashSet<i64>,
    main_ids: &BTreeSet<i64>,
    rel: &Relation<'_>,
    qid: &str,
    endpoints: &WayEndpoints<'_>,
    out: &mut Vec<Value>,
) {
    let name = raw::tag(&rel.tags, "name").trim();
    if name.is_empty() || endpoints.is_empty() {
        return;
    }
    let Some(main_ways) = main_ids.iter().map(|id| {
        ways.get(id).copied().filter(|way| way.nodes.len() >= 2)
    }).collect::<Option<Vec<_>>>() else {
        return;
    };
    let mut counts = HashMap::new();
    for way in &main_ways {
        for &node in way.nodes.iter() {
            *counts.entry(node).or_insert(0usize) += 1;
        }
    }
    let mut connections = BTreeMap::<i64, BTreeSet<i64>>::new();
    for way in main_ways {
        for (at_start, node) in [(true, way.nodes[0]), (false, way.nodes[way.nodes.len() - 1])] {
            if counts[&node] != 1 || !nodes.contains(&node) {
                continue;
            }
            let Some(at_node) = endpoints.get(&(name, node)) else {
                continue;
            };
            let mut candidates = at_node.iter().filter(|&&(id, candidate_at_start)| {
                let candidate = ways[&id];
                let wikidata = raw::tag(&candidate.tags, "wikidata");
                candidate_at_start != at_start
                    && (wikidata.is_empty() || wikidata == qid)
                    && candidate.nodes.iter().all(|n| *n == node || !counts.contains_key(n))
            });
            if let Some(&(id, _)) = candidates.next() {
                if candidates.next().is_none() {
                    connections.entry(id).or_default().insert(node);
                }
            }
        }
    }
    for (way_id, node_ids) in connections {
        out.push(finding(
            "same_name_waterway_continuation",
            format!("OSM-Way {way_id} ist eine mögliche gleichnamige Fortsetzung der Wasserweg-Relation {}", rel.id),
            "warning",
            qid,
            Some("way"),
            Some(way_id),
            json!({"relation_id":rel.id,"connection_node_ids":node_ids}),
        ));
    }
}

fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 45 {
        return Err("invalid structural QA schema".into());
    }
    let nodes: HashSet<_> = r.node_ids.iter().copied().collect();
    if nodes.len() != r.node_ids.len() {
        return Err("duplicate QA node".into());
    }
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.key, w).is_some() {
            return Err("duplicate QA way".into());
        }
    }
    let relation_keys: HashSet<_> = r.relation_keys.iter().copied().collect();
    if relation_keys.len() != r.relation_keys.len() {
        return Err("duplicate QA relation key".into());
    }
    let relation_tags: HashMap<_, _> = r.relations.iter().map(|rel| (rel.id, &rel.tags)).collect();
    let waterway_relations: Vec<_> = r
        .relations
        .iter()
        .filter(|rel| {
            raw::waterway(&raw::Relation {
                id: rel.id,
                tags: rel.tags.as_ref().clone(),
                members: Vec::new(),
            })
        })
        .collect();
    let mut relations: Vec<_> = waterway_relations.iter().copied()
        .filter(|rel| r.selected_ids.as_ref().is_none_or(|selected| selected.contains(&river(rel))))
        .collect();
    let names = relations.iter().map(|rel| raw::tag(&rel.tags, "name").trim())
        .filter(|name| !name.is_empty()).collect();
    let continuations = continuation_ways(&r.ways, &waterway_relations, &names);
    let mut grouped: BTreeMap<String, Vec<i64>> = BTreeMap::new();
    for rel in &relations {
        grouped.entry(river(rel)).or_default().push(rel.id)
    }
    let mut out = Vec::new();
    for (qid, mut matching) in grouped {
        if matching.len() > 1 {
            matching.sort();
            out.push(finding("multiple_main_relations",format!("Mehrere Wasserweg-Relationen tragen {qid}: {}; bitte auf doppelte oder aufgeteilte Relation prüfen",ids(matching.iter().copied())),"warning",&qid,None,None,json!({"relation_ids":matching})));
        }
    }
    relations.sort_by_key(|rel| rel.id);
    for rel in relations {
        let qid = river(rel);
        let id = rel.id;
        let prepared: Vec<Member> = rel
            .members
            .iter()
            .map(|m| {
                Ok(Member {
                    kind: m.kind.clone(),
                    role: m.role.clone(),
                    reference: match &m.reference {
                        None => None,
                        Some(v) => Some(v.as_i64().ok_or("invalid QA member reference")?),
                    },
                })
            })
            .collect::<Result<_, String>>()?;
        let members: Vec<_> = prepared.iter().filter(|m| m.reference.is_some()).collect();
        let way_members: Vec<_> = members
            .iter()
            .copied()
            .filter(|m| m.kind.as_deref() == Some("way"))
            .collect();
        let main: Vec<_> = way_members
            .iter()
            .copied()
            .filter(|m| main_role(role(m)))
            .collect();
        let sides = way_members.iter().filter(|m| side_role(role(m))).count();
        let nested: Vec<_> = members
            .iter()
            .copied()
            .filter(|m| m.kind.as_deref() == Some("relation") && main_role(role(m)))
            .collect();
        if main.is_empty() && nested.is_empty() {
            let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
            for m in &way_members {
                *counts.entry(role(m)).or_default() += 1
            }
            let summary = counts
                .iter()
                .map(|(s, n)| format!("{n} {}", if s.is_empty() { "<leer>" } else { s }))
                .collect::<Vec<_>>()
                .join(", ");
            let message = if sides > 0 {
                format!("OSM-Relation {id} besitzt {sides} Nebenlauf-Way-Mitglieder ({summary}), aber keinen Hauptlauf mit leerer Rolle oder role=main_stream")
            } else {
                format!("OSM-Relation {id} besitzt keine Hauptlauf-Way-Mitglieder mit leerer Rolle oder role=main_stream")
            };
            out.push(finding(
                "waterway_relation_without_main_stream",
                message,
                "error",
                &qid,
                Some("relation"),
                Some(id),
                json!({"main_way_members":0,"side_way_members":sides,"member_roles":counts}),
            ));
        } else if main.is_empty() {
            let mut nested_ids: Vec<_> = nested.iter().map(|m| m.reference.unwrap()).collect();
            nested_ids.sort();
            out.push(finding("nested_main_relation_unsupported",format!("OSM-Relation {id} verwendet ausschließlich verschachtelte Relationen als Hauptlauf; dieser Aufbau wird noch nicht als Hauptgraph unterstützt"),"error",&qid,Some("relation"),Some(id),json!({"nested_relation_ids":nested_ids})));
        }
        let unknown: BTreeSet<_> = members
            .iter()
            .map(|m| role(m))
            .filter(|s| !main_role(s) && !side_role(s) && !matches!(*s, "spring" | "mouth"))
            .collect();
        if !unknown.is_empty() {
            out.push(finding(
                "unknown_waterway_member_role",
                format!(
                    "OSM-Relation {id} verwendet unbekannte Member-Rollen: {}",
                    unknown.iter().copied().collect::<Vec<_>>().join(", ")
                ),
                "warning",
                &qid,
                Some("relation"),
                Some(id),
                json!({"roles":unknown}),
            ));
        }
        let tributary_ids: BTreeSet<_> = members
            .iter()
            .filter(|m| m.kind.as_deref() == Some("relation") && role(m) == "tributary")
            .filter_map(|m| m.reference)
            .filter(|id| {
                relation_tags.get(id).is_some_and(|tags| {
                    raw::waterway(&raw::Relation {
                        id: *id,
                        tags: (*tags).as_ref().clone(),
                        members: Vec::new(),
                    })
                })
            })
            .collect();
        if !tributary_ids.is_empty() {
            out.push(finding(
                "deprecated_waterway_tributary_relation",
                format!(
                    "OSM-Relation {id} enthält Wasserweg-Relationen mit der veralteten Rolle tributary: {}",
                    ids(tributary_ids.iter().copied())
                ),
                "warning",
                &qid,
                Some("relation"),
                Some(id),
                json!({"relation_ids":tributary_ids}),
            ));
        }
        let mut identities: BTreeMap<(Option<&str>, i64), usize> = BTreeMap::new();
        for m in &members {
            *identities
                .entry((m.kind.as_deref(), m.reference.unwrap()))
                .or_default() += 1
        }
        let duplicates: Vec<_> = identities
            .iter()
            .filter(|(_, count)| **count > 1)
            .map(|(identity, _)| *identity)
            .collect();
        if duplicates.len() > 1
            && duplicates.iter().any(|(kind, _)| kind.is_none())
            && duplicates.iter().any(|(kind, _)| kind.is_some())
        {
            return Err("mixed missing QA member types cannot be sorted".into());
        }
        if !duplicates.is_empty() {
            let list = duplicates
                .iter()
                .map(|(kind, id)| json!({"object_type":kind,"osm_id":id}))
                .collect::<Vec<_>>();
            let summary = duplicates
                .iter()
                .map(|(kind, id)| format!("{} {id}", kind.unwrap_or("None")))
                .collect::<Vec<_>>()
                .join(", ");
            out.push(finding(
                "duplicate_main_relation_members",
                format!("OSM-Relation {id} enthält Mitglieder mehrfach: {summary}"),
                "warning",
                &qid,
                Some("relation"),
                Some(id),
                json!({"members":list}),
            ));
        }
        let missing: Vec<_> = identities
            .keys()
            .copied()
            .filter(|(kind, id)| match kind {
                Some("node") => !nodes.contains(id),
                Some("way") => !ways.contains_key(id),
                Some("relation") => !relation_keys.contains(id),
                _ => false,
            })
            .collect();
        if !missing.is_empty() {
            let list = missing
                .iter()
                .map(|(kind, id)| json!({"object_type":kind,"osm_id":id}))
                .collect::<Vec<_>>();
            let summary = missing
                .iter()
                .map(|(kind, id)| format!("{} {id}", kind.unwrap()))
                .collect::<Vec<_>>()
                .join(", ");
            out.push(finding(
                "missing_main_relation_members",
                format!("OSM-Relation {id} verweist auf nicht geladene Mitglieder: {summary}"),
                "error",
                &qid,
                Some("relation"),
                Some(id),
                json!({"members":list}),
            ));
        }
        let main_ids: BTreeSet<_> = main.iter().map(|m| m.reference.unwrap()).collect();
        if nested.is_empty() {
            continuation_findings(&ways, &nodes, &main_ids, rel, &qid, &continuations, &mut out);
        }
        let relation_codes = fgkz_codes(&rel.tags);
        if relation_codes.is_empty() && nested.is_empty() {
            if let Some(first_way) = main_ids.first().and_then(|id| ways.get(id)) {
                let common_codes = fgkz_codes(&first_way.tags);
                if common_codes.len() == 1
                    && main_ids.iter().all(|id| {
                        ways.get(id).is_some_and(|way| fgkz_codes(&way.tags) == common_codes)
                    })
                {
                    let code = common_codes.first().unwrap();
                    out.push(finding(
                        "move_main_way_fgkz_to_relation",
                        format!(
                            "Alle Hauptlauf-Ways von OSM-Relation {id} tragen ref:fgkz={code}; Kennzahl an der Relation eintragen"
                        ),
                        "warning",
                        &qid,
                        Some("relation"),
                        Some(id),
                        json!({"way_ids":main_ids,"fgkz":code}),
                    ));
                }
            }
        }
        for way_id in main_ids {
            let Some(way) = ways.get(&way_id) else {
                continue;
            };
            if !relation_codes.is_empty() && fgkz_codes(&way.tags) == relation_codes {
                let codes: Vec<_> = relation_codes.iter().copied().collect();
                out.push(finding(
                    "redundant_main_way_fgkz",
                    format!(
                        "OSM-Way {way_id} wiederholt ref:fgkz={} aus der Wasserweg-Relation {id}",
                        codes.join(";")
                    ),
                    "warning",
                    &qid,
                    Some("way"),
                    Some(way_id),
                    json!({"relation_id":id,"fgkz_codes":codes}),
                ));
            }
            let metadata: BTreeMap<_, _> = ["image", "wikimedia_commons", "wikipedia"]
                .into_iter()
                .filter_map(|key| {
                    let value = raw::tag(&way.tags, key).trim();
                    let relation_value = raw::tag(&rel.tags, key).trim();
                    (!value.is_empty() && (relation_value.is_empty() || relation_value == value))
                        .then_some((key, value))
                })
                .collect();
            if !metadata.is_empty() {
                let keys = metadata.keys().copied().collect::<Vec<_>>().join(", ");
                out.push(finding(
                    "main_way_relation_metadata",
                    format!(
                        "OSM-Way {way_id} trägt allgemeine Metadaten ({keys}); Pflege an Wasserweg-Relation {id} prüfen"
                    ),
                    "warning",
                    &qid,
                    Some("way"),
                    Some(way_id),
                    json!({"relation_id":id,"tags":metadata}),
                ));
            }
            if !raw::flowing(raw::tag(&way.tags, "waterway"))
                && !(raw::untyped(&way.tags) && raw::flowing(raw::tag(&rel.tags, "waterway")))
            {
                let waterway = way.tags.get("waterway");
                let display = waterway
                    .filter(|s| !s.is_empty())
                    .map(String::as_str)
                    .unwrap_or("<fehlt>");
                out.push(finding("unsupported_main_waterway_type",format!("OSM-Way {way_id} ist Hauptlauf-Mitglied von Relation {id}, wird mit waterway={display} aber nicht als hydrologische Linie unterstützt"),"error",&qid,Some("way"),Some(way_id),json!({"relation_id":id,"waterway":waterway})));
            }
            let missing: BTreeSet<_> = way
                .nodes
                .iter()
                .copied()
                .filter(|n| !nodes.contains(n))
                .collect();
            if !missing.is_empty() {
                out.push(finding(
                    "missing_main_way_nodes",
                    format!(
                        "OSM-Way {way_id} des Hauptflusses enthält nicht geladene Nodes: {}",
                        ids(missing.iter().copied())
                    ),
                    "error",
                    &qid,
                    Some("way"),
                    Some(way_id),
                    json!({"relation_id":id,"node_ids":missing}),
                ));
            }
        }
    }
    Ok(json!({"schema_version":1,"findings":out}))
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}

/// Run the same rules over retained records without copying Way geometry/tags.
pub(super) fn retained(
    data: &crate::pbf::Imported,
    selected_ids: Option<HashSet<String>>,
) -> Result<Value, String> {
    let order = data
        .order
        .as_ref()
        .ok_or("missing dataset insertion order")?;
    build(Request {
        schema_version: 45,
        node_ids: order.nodes.clone(),
        relation_keys: order.relations.clone(),
        ways: order
            .ways
            .iter()
            .map(|id| {
                let way = &data.ways[id];
                Way {
                    key: *id,
                    nodes: Cow::Borrowed(&way.nodes),
                    tags: Cow::Borrowed(&way.tags),
                }
            })
            .collect(),
        relations: order
            .relations
            .iter()
            .map(|id| {
                let rel = &data.relations[id];
                Relation {
                    id: *id,
                    tags: Cow::Borrowed(&rel.tags),
                    members: rel
                        .members
                        .iter()
                        .map(|m| RawMember {
                            kind: Some(m.kind.clone()),
                            reference: m.r#ref.map(|id| json!(id)),
                            role: m.role.clone(),
                        })
                        .collect(),
                }
            })
            .collect(),
        selected_ids,
    })
}
