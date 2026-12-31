//! Model-dependent OSM QA, including topology evidence and named candidates.
use crate::raw::{self, Tags};
use serde::Deserialize;
use serde_json::{json, Value};
use std::borrow::Cow;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    kind: Option<String>,
    reference: Option<Value>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    key: i64,
    id: i64,
    tags: Tags,
    members: Vec<Member>,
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
struct Branch {
    name: Option<String>,
    waterway_type: Option<String>,
    relation_id: Option<i64>,
    way_id: i64,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Object {
    name: Option<String>,
    object_type: String,
    osm_id: i64,
    kind: Option<String>,
    connection_kind: Option<String>,
    downstream_node_id: Option<i64>,
    upstream_node_id: Option<i64>,
    downstream_km: Option<f64>,
    upstream_km: Option<f64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Model {
    wikidata_id: String,
    main_path: Vec<i64>,
    mouth_node_id: Option<i64>,
    branches: Vec<Branch>,
    source_branches: Vec<Branch>,
    passages: Vec<Object>,
    source_waterbody: Option<Object>,
    mouth_receiver: Option<Object>,
    metadata: Value,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request<'a> {
    schema_version: u32,
    node_ids: Vec<i64>,
    #[serde(default)]
    spring_node_ids: HashSet<i64>,
    #[serde(default)]
    node_coordinates: HashMap<i64, [f64; 2]>,
    geos_runtime: Option<(String, String)>,
    ways: Vec<Way<'a>>,
    relations: Vec<Relation>,
    main_way_ids: Vec<i64>,
    main_edges: Vec<[i64; 2]>,
    model: Model,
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
        .map(|n| n.to_string())
        .collect::<Vec<_>>()
        .join(", ")
}
fn member_ids(rel: &Relation) -> Result<Vec<i64>, String> {
    rel.members
        .iter()
        .filter(|m| m.kind.as_deref() == Some("way") && m.reference.is_some())
        .map(|m| {
            m.reference
                .as_ref()
                .unwrap()
                .as_i64()
                .ok_or_else(|| "invalid model QA reference".into())
        })
        .collect()
}
fn truth(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn display(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(s) => s.clone(),
        _ => v.to_string(),
    }
}
fn field(d: &Value, key: &str) -> Result<String, String> {
    d.get(key)
        .map(display)
        .ok_or_else(|| format!("missing QA diagnostic {key}"))
}
fn diagnostics<'a>(m: &'a Model, key: &str) -> Result<&'a [Value], String> {
    match m.metadata.get(key) {
        None => Ok(&[]),
        Some(Value::Array(a)) => Ok(a),
        _ => Err("invalid model QA diagnostic collection".into()),
    }
}
fn destination_finding(
    relation: &Relation,
    receiver: &Object,
    receiver_tags: Option<&Tags>,
    river_id: &str,
) -> Option<Value> {
    let destination = relation.tags.get("destination")?.trim();
    if destination.is_empty() {
        return None;
    }
    let primary_name = receiver_tags
        .and_then(|tags| tags.get("name").map(|v| v.as_str()))
        .or(receiver.name.as_deref())?
        .trim();
    if primary_name.is_empty() {
        return None;
    }
    let normalize = |name: &str| {
        name.split_whitespace()
            .collect::<Vec<_>>()
            .join(" ")
            .to_lowercase()
    };
    let actual = normalize(destination);
    if actual == normalize(primary_name) {
        return None;
    }
    let alias = receiver_tags
        .into_iter()
        .flat_map(|tags| tags.iter())
        .filter(|(key, _)| {
            let (base, suffix) = key.split_once(':').unwrap_or((key.as_str(), ""));
            let language = suffix.split('-').next().unwrap_or("");
            let localized = (2..=3).contains(&language.len())
                && language.bytes().all(|byte| byte.is_ascii_alphabetic())
                && !suffix.contains(':');
            (suffix.is_empty() || localized)
                && (matches!(
                    base,
                    "alt_name"
                        | "loc_name"
                        | "official_name"
                        | "short_name"
                        | "old_name"
                        | "reg_name"
                        | "int_name"
                        | "nat_name"
                ) || (base == "name" && localized))
        })
        .flat_map(|(_, names)| names.split(';'))
        .any(|name| normalize(name) == actual);
    let (code, severity, message) = if alias {
        ("relation_destination_alias", "warning", format!(
            "destination=„{destination}“ ist ein Alternativname des erkannten Mündungsgewässers. Dessen Hauptname lautet „{primary_name}“."
        ))
    } else {
        ("relation_destination_mismatch", "error", format!(
            "destination=„{destination}“ stimmt nicht mit dem Namen „{primary_name}“ des erkannten Mündungsgewässers überein."
        ))
    };
    Some(finding(
        code,
        message,
        severity,
        river_id,
        Some("relation"),
        Some(relation.id),
        json!({"destination":destination,"expected_destination":primary_name,
            "receiver_object_type":receiver.object_type,"receiver_osm_id":receiver.osm_id}),
    ))
}

fn build(r: Request) -> Result<Value, String> {
    build_with_nodes(r, None)
}

fn build_with_nodes(
    r: Request,
    retained: Option<&crate::node_store::Nodes>,
) -> Result<Value, String> {
    if r.schema_version != 46 {
        return Err("invalid model QA schema".into());
    }
    let nodes: HashSet<_> = r.node_ids.iter().copied().collect();
    if nodes.len() != r.node_ids.len() {
        return Err("duplicate model QA node".into());
    }
    let exists = |id: &i64| match retained {
        Some(data) => data.contains_key(id),
        None => nodes.contains(id),
    };
    let mut ways = HashMap::new();
    let mut relations = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.key, w).is_some() {
            return Err("duplicate model QA way".into());
        }
    }
    for rel in &r.relations {
        if relations.insert(rel.key, rel).is_some() {
            return Err("duplicate model QA relation".into());
        }
    }
    let m = &r.model;
    let qid = &m.wikidata_id;
    let mut out = Vec::new();
    if let Some(mouth_id) = m
        .mouth_node_id
        .filter(|id| m.mouth_receiver.is_none() && m.main_path.first() == Some(id) && exists(id))
    {
        out.push(finding(
            "missing_mouth_receiver",
            format!(
                "Am Endknoten {mouth_id} wurde im OSM-Extrakt kein Anschluss an ein Fließgewässer, ein stehendes Gewässer oder das Meer erkannt."
            ),
            "error",
            qid,
            Some("node"),
            Some(mouth_id),
            Value::Null,
        ));
    }
    if let Some(receiver) = m.mouth_receiver.as_ref().filter(|receiver| {
        receiver.kind.as_deref() == Some("sea")
            && receiver
                .name
                .as_deref()
                .is_none_or(|name| name.trim().is_empty())
    }) {
        out.push(finding(
            "unnamed_sea_mouth_receiver",
            "Für das an der Mündung erkannte Meer fehlt der Name.".into(),
            "error",
            qid,
            Some(receiver.object_type.as_str()),
            Some(receiver.osm_id),
            json!({"mouth_node_id": m.mouth_node_id}),
        ));
    }
    let target: Vec<_> = r
        .relations
        .iter()
        .filter(|rel| {
            rel.tags.get("wikidata").map(|v| v.as_str()) == Some(qid.as_str())
                && raw::waterway(&raw::Relation {
                    id: rel.id,
                    tags: rel.tags.clone(),
                    members: Vec::new(),
                })
        })
        .collect();
    if target.len() > 1 {
        let mut relation_ids: Vec<_> = target.iter().map(|rel| rel.id).collect();
        relation_ids.sort();
        out.push(finding("multiple_main_relations",format!("Mehrere Wasserweg-Relationen tragen {qid}: {}; bitte auf doppelte oder aufgeteilte Relation prüfen",ids(relation_ids.iter().copied())),"warning",qid,None,None,json!({"relation_ids":relation_ids})));
    }
    let role_relation = match target.as_slice() {
        [rel] => Some(*rel),
        [] if qid.starts_with('R') => r.relations.iter().find(|rel| {
            rel.tags.get("wikidata").is_none_or(|v| v.is_empty())
                && *qid == format!("R{}", rel.id)
                && raw::waterway(&raw::Relation {
                    id: rel.id,
                    tags: rel.tags.clone(),
                    members: Vec::new(),
                })
        }),
        _ => None,
    };
    let main_ids: BTreeSet<_> = r.main_way_ids.iter().copied().collect();
    if qid.starts_with('Q') && target.is_empty() && main_ids.len() > 1 {
        let mut missing = Vec::new();
        let mut tagged = Vec::new();
        for id in &main_ids {
            let Some(way) = ways.get(id) else { continue };
            if raw::tag(&way.tags, "name").trim().is_empty() {
                continue;
            }
            match raw::tag(&way.tags, "wikidata") {
                "" => missing.push(*id),
                value if value == qid => tagged.push(*id),
                _ => (),
            }
        }
        if !missing.is_empty() && !tagged.is_empty() {
            let mut affected = tagged;
            affected.extend(&missing);
            out.push(finding(
                "incomplete_waterway_wikidata",
                format!("Nur ein Teil des Hauptlaufs trägt wikidata={qid}. Bei folgenden Wegen fehlt die Kennung: {}. Alternativ eine gemeinsame Wasserweg-Relation mit dieser Kennung verwenden.", ids(missing.iter().copied())),
                "error", qid, None, None,
                json!({"way_ids":affected, "missing_way_ids":missing}),
            ));
        }
    }
    if let Some((receiver, kind)) = m.mouth_receiver.as_ref().and_then(|receiver| {
        let kind = receiver.kind.as_deref()?;
        (receiver.connection_kind.as_deref() != Some("continuation")
            && (raw::catalogue(kind)
                || matches!(kind, "lake" | "pond" | "reservoir" | "basin" | "water")))
        .then_some((receiver, kind))
    }) {
        let receiver_tags = match receiver.object_type.as_str() {
            "way" => ways
                .get(&receiver.osm_id)
                .map(|object| object.tags.as_ref()),
            "relation" => relations.get(&receiver.osm_id).map(|object| &object.tags),
            _ => None,
        };
        let tidal_receiver = kind == "tidal_channel"
            || receiver_tags.is_some_and(|tags| {
                raw::tag(tags, "tidal") == "yes"
                    || raw::tag(tags, "estuary") == "yes"
                    || raw::marine(raw::tag(tags, "natural"), raw::tag(tags, "water"))
            });
        if !tidal_receiver {
            let tagged_ways = main_ids.iter().copied().filter_map(|id| {
                let way = ways.get(&id)?;
                raw::catalogue(raw::tag(&way.tags, "waterway"))
                    .then(|| ("way", id, way.tags.as_ref()))
            });
            let tagged_relation = role_relation
                .into_iter()
                .map(|rel| ("relation", rel.id, &rel.tags));
            for (object_type, osm_id, tags) in tagged_relation.chain(tagged_ways) {
                if let Some(tidal) = tags.get("tidal") {
                    out.push(finding(
                        "tidal_tag_at_inland_mouth",
                        format!("Gezeitenangabe tidal=„{tidal}“ prüfen. Der Hauptlauf mündet in ein Binnengewässer. Gezeiteneinfluss flussaufwärts ist möglich."),
                        "warning", qid, Some(object_type), Some(osm_id),
                        json!({"tidal":tidal,"receiver_object_type":receiver.object_type,
                            "receiver_osm_id":receiver.osm_id,"receiver_kind":kind}),
                    ));
                }
            }
        }
    }
    if let Some(rel) = role_relation {
        // Only include ways sharing a main-path edge at the reported node.
        // A tributary or another branch can meet the same node.
        let role_ways = |targets: &BTreeSet<i64>| {
            let edges: HashSet<_> = m
                .main_path
                .windows(2)
                .filter(|pair| targets.contains(&pair[0]) || targets.contains(&pair[1]))
                .map(|pair| (pair[0].min(pair[1]), pair[0].max(pair[1])))
                .collect();
            main_ids
                .iter()
                .copied()
                .filter(|id| {
                    ways.get(id).is_some_and(|way| {
                        way.nodes.windows(2).any(|pair| {
                            edges.contains(&(pair[0].min(pair[1]), pair[0].max(pair[1])))
                        })
                    })
                })
                .collect::<Vec<_>>()
        };
        if let Some(receiver) = &m.mouth_receiver {
            let tags = match receiver.object_type.as_str() {
                "way" => ways
                    .get(&receiver.osm_id)
                    .map(|object| object.tags.as_ref()),
                "relation" => relations.get(&receiver.osm_id).map(|object| &object.tags),
                _ => None,
            };
            if let Some(result) = destination_finding(rel, receiver, tags, qid) {
                out.push(result);
            }
        }
        if let Some(mouth_id) = m.mouth_node_id.filter(|id| exists(id)) {
            let has_mouth = rel.members.iter().any(|member| {
                member.kind.as_deref() == Some("node")
                    && member.role.as_deref() == Some("mouth")
                    && member.reference.as_ref().and_then(Value::as_i64) == Some(mouth_id)
            });
            if !has_mouth {
                out.push(finding(
                    "missing_mouth_relation_member",
                    format!(
                        "OSM-Relation {} führt den erkannten Mündungsknoten {mouth_id} nicht als Mitglied mit role=mouth",
                        rel.id
                    ),
                    "warning",
                    qid,
                    Some("relation"),
                    Some(rel.id),
                    json!({"mouth_node_id":mouth_id,
                           "way_ids":role_ways(&BTreeSet::from([mouth_id]))}),
                ));
            }
        }
        let spring_members: HashSet<_> = rel
            .members
            .iter()
            .filter(|member| {
                member.kind.as_deref() == Some("node") && member.role.as_deref() == Some("spring")
            })
            .filter_map(|member| member.reference.as_ref().and_then(Value::as_i64))
            .collect();
        let missing_springs: BTreeSet<_> = m
            .main_path
            .iter()
            .copied()
            .filter(|id| {
                r.spring_node_ids.contains(id) && exists(id) && !spring_members.contains(id)
            })
            .collect();
        if !missing_springs.is_empty() {
            out.push(finding(
                "missing_spring_relation_members",
                format!(
                    "OSM-Relation {} führt Quellknoten am Hauptlauf nicht als Mitglieder mit role=spring: {}",
                    rel.id,
                    ids(missing_springs.iter().copied())
                ),
                "warning",
                qid,
                Some("relation"),
                Some(rel.id),
                json!({"spring_node_ids":missing_springs,
                       "way_ids":role_ways(&missing_springs)}),
            ));
        }
    }
    for rel in target {
        let member_way_ids = member_ids(rel)?;
        let missing: BTreeSet<_> = member_way_ids
            .iter()
            .copied()
            .filter(|id| !ways.contains_key(id))
            .collect();
        if !missing.is_empty() {
            out.push(finding(
                "missing_main_relation_members",
                format!(
                    "OSM-Relation {} verweist auf nicht geladene Way-Mitglieder: {}",
                    rel.id,
                    ids(missing.iter().copied())
                ),
                "error",
                qid,
                Some("relation"),
                Some(rel.id),
                json!({"way_ids":missing}),
            ));
        }
        let mut counts = BTreeMap::new();
        for id in member_way_ids {
            *counts.entry(id).or_insert(0usize) += 1
        }
        let duplicates: Vec<_> = counts
            .into_iter()
            .filter(|(_, n)| *n > 1)
            .map(|(id, _)| id)
            .collect();
        if !duplicates.is_empty() {
            out.push(finding(
                "duplicate_main_relation_members",
                format!(
                    "OSM-Relation {} enthält Way-Mitglieder mehrfach: {}",
                    rel.id,
                    ids(duplicates.iter().copied())
                ),
                "warning",
                qid,
                Some("relation"),
                Some(rel.id),
                json!({"way_ids":duplicates}),
            ));
        }
    }
    for id in &main_ids {
        let Some(way) = ways.get(id) else { continue };
        if !raw::flowing(raw::tag(&way.tags, "waterway")) {
            let waterway = way
                .tags
                .get("waterway")
                .map(|v| v.as_str())
                .unwrap_or("<fehlt>");
            out.push(finding("unsupported_main_waterway_type",format!("OSM-Way {id} ist als Hauptlauf identifiziert, wird mit waterway={waterway} aber nicht als hydrologische Linie unterstützt; der Hauptlauf kann dadurch vorzeitig enden"),"error",qid,Some("way"),Some(*id),Value::Null));
        }
        let missing: BTreeSet<_> = way.nodes.iter().copied().filter(|n| !exists(n)).collect();
        if !missing.is_empty() {
            out.push(finding(
                "missing_main_way_nodes",
                format!(
                    "OSM-Way {id} des Hauptflusses enthält nicht geladene Nodes: {}",
                    ids(missing.iter().copied())
                ),
                "error",
                qid,
                Some("way"),
                Some(*id),
                json!({"node_ids":missing}),
            ));
        }
    }
    let mut adjacency: HashMap<i64, Vec<i64>> = HashMap::new();
    for [a, b] in &r.main_edges {
        adjacency.entry(*a).or_default().push(*b);
        adjacency.entry(*b).or_default().push(*a)
    }
    let mut seen = HashSet::new();
    let mut count = 0;
    for start in adjacency.keys() {
        if !seen.insert(*start) {
            continue;
        }
        count += 1;
        let mut stack = vec![*start];
        while let Some(n) = stack.pop() {
            for next in &adjacency[&n] {
                if seen.insert(*next) {
                    stack.push(*next)
                }
            }
        }
    }
    if count > 1 {
        out.push(finding("disconnected_main_relation",format!("Der Hauptfluss zerfällt in {count} unverbundene Komponenten; nur die längste kann als Hauptlauf verwendet werden"),"error",qid,None,None,Value::Null));
    }
    for d in diagnostics(m, "unresolved_side_stream_components")? {
        let reason = d.get("reason").and_then(Value::as_str).unwrap_or("");
        let message=match reason {
            "reversed_canal_way"=>format!("OSM-Way {} des rückmündenden Kanals {} widerspricht der durch das Anschlussgewässer belegten Fließrichtung; beide Kanalanschlüsse werden dargestellt, OSM-Richtung prüfen.",field(d,"way_id")?,field(d,"canal_id")?),
            "cycle"=>format!("Das innere Seitennetz zwischen den Nodes {} und {} enthält einen gerichteten Zyklus; zusätzliche Pfade werden nicht dargestellt",field(d,"outlet_node_id")?,field(d,"inlet_node_id")?),
            "too_large" if d.get("branch_node_count").is_some()=>format!("Das innere Seitennetz zwischen den Nodes {} und {} hat {} Verzweigungsknoten und überschreitet das Prüflimit von {}; zusätzliche Pfade werden nicht dargestellt",field(d,"outlet_node_id")?,field(d,"inlet_node_id")?,field(d,"branch_node_count")?,field(d,"limit")?),
            "too_large"=>format!("Das innere Seitennetz zwischen den Nodes {} und {} umfasst {} Knoten und überschreitet das Prüflimit von {}; zusätzliche Pfade werden nicht dargestellt",field(d,"outlet_node_id")?,field(d,"inlet_node_id")?,field(d,"node_count")?,field(d,"limit")?),
            "path_limit"=>format!("Das innere Seitennetz zwischen den Nodes {} und {} besitzt mehr als {} alternative Pfade; weitere Pfade werden nicht dargestellt",field(d,"outlet_node_id")?,field(d,"inlet_node_id")?,field(d,"limit")?),
            _=>continue
        };
        let mut details = serde_json::Map::new();
        for key in [
            "node_ids",
            "way_ids",
            "node_count",
            "branch_node_count",
            "limit",
            "canal_id",
            "parent_relation_id",
        ] {
            if let Some(v) = d.get(key) {
                details.insert(key.into(), v.clone());
            }
        }
        let reversed = reason == "reversed_canal_way";
        let id = if reversed {
            d.get("way_id").and_then(Value::as_i64)
        } else {
            None
        };
        out.push(finding(
            &format!("side_network_{reason}"),
            message,
            if reversed { "error" } else { "warning" },
            qid,
            if reversed { Some("way") } else { None },
            id,
            Value::Object(details),
        ));
    }
    for d in diagnostics(m, "terminal_connection_diagnostics")? {
        let reason = d
            .get("reason")
            .ok_or("missing terminal QA reason")?
            .as_str()
            .unwrap_or("");
        let message=match reason {
            "overlapping_identity"=>"Die Anschlussrelation enthält auch Ways des Kanals; Gewässerzuordnung prüfen.",
            "additional_contacts"=>"Das Anschlussgewässer berührt den Kanal zusätzlich zwischen Quelle und Mündung; Kontakte prüfen.",
            "uncertain_parent_direction"=>"Zwischen den Kanalenden ist keine eindeutige gerichtete Verbindung nachgewiesen; OSM-Way-Richtungen prüfen.",
            "incomplete_parent_continuation"=>"Die Fortsetzung des Anschlussgewässers vor der Ausleitung oder hinter der Rückmündung fehlt im Datensatz.",
            "multiple_parent_rivers"=>"Mehrere Anschlussrelationen passen zu beiden Kanalenden; Gewässeridentität prüfen.",
            _=>"Gemeinsames Anschlussgewässer des Kanals nicht eindeutig bestimmbar."
        };
        let mut details = d
            .as_object()
            .ok_or("invalid terminal QA diagnostic")?
            .clone();
        let relation_ids = match d.get("relation_ids").filter(|v| truth(v)) {
            Some(v) => v.clone(),
            None => json!([d
                .get("relation_id")
                .ok_or("missing terminal QA relation id")?]),
        };
        details.insert("relation_ids".into(), relation_ids);
        out.push(finding(
            "uncertain_terminal_parent_connection",
            message.into(),
            "error",
            qid,
            d.get("relation_id")
                .filter(|v| truth(v))
                .map(|_| "relation"),
            d.get("relation_id").and_then(Value::as_i64),
            Value::Object(details),
        ));
    }
    for d in diagnostics(m, "incomplete_side_stream_paths")? {
        let id = d
            .get("way_id")
            .and_then(Value::as_i64)
            .ok_or("invalid incomplete QA way id")?;
        let segments = d
            .get("missing_segments")
            .and_then(Value::as_array)
            .ok_or("missing QA segments")?
            .iter()
            .map(|s| {
                let pair = s
                    .as_array()
                    .filter(|s| s.len() == 2)
                    .ok_or("invalid QA segment")?;
                Ok(format!("{}–{}", display(&pair[0]), display(&pair[1])))
            })
            .collect::<Result<Vec<_>, String>>()?
            .join(", ");
        out.push(finding("incomplete_side_stream_path",format!("OSM-Way {id} hat keine durchgängige Seitenlaufroute: Die Segmente {segments} fehlen im Gewässergraphen. Fehlende Nodes oder unvollständigen Extrakt prüfen; eine Rückmündung wird nicht angenommen."),"error",qid,Some("way"),Some(id),d.clone()));
    }
    let index: HashMap<_, _> = m
        .main_path
        .iter()
        .enumerate()
        .map(|(i, n)| (*n, i))
        .collect();
    // The tunnel=* exception belongs only to the flowline check. Mark
    // individual main-path edges so adjacent open stretches are still checked.
    let mut tunnel_edges = vec![false; m.main_path.len().saturating_sub(1)];
    for id in &main_ids {
        let Some(way) = ways.get(id) else { continue };
        let tunnel = way.tags.contains_key("tunnel");
        let mut up = 0;
        let mut down = 0;
        for pair in way.nodes.windows(2) {
            let (Some(a), Some(b)) = (index.get(&pair[0]), index.get(&pair[1])) else {
                continue;
            };
            if a.abs_diff(*b) != 1 {
                continue;
            }
            if tunnel {
                tunnel_edges[*a.min(b)] = true;
            }
            if b > a {
                up += 1
            } else {
                down += 1
            }
        }
        if up > 0 {
            let (code, message) = if down == 0 {
                ("reversed_main_way",format!("OSM-Way {id} verläuft auf dem erkannten Hauptlauf vollständig entgegen der Fließrichtung"))
            } else {
                (
                    "mixed_main_way_direction",
                    format!(
                        "OSM-Way {id} wechselt innerhalb des erkannten Hauptlaufs seine Richtung"
                    ),
                )
            };
            out.push(finding(code,message,"error",qid,Some("way"),Some(*id),json!({"node_ids":way.nodes.iter().filter(|n|index.contains_key(n)).collect::<Vec<_>>()})));
        }
    }
    let mut geos = None;
    // A single flowline can traverse adjacent water polygons without being
    // split at their common shore. Never extend coverage across a dry edge.
    let mut water_edges = vec![false; m.main_path.len().saturating_sub(1)];
    let mut passages = Vec::new();
    for passage in &m.passages {
        if !matches!(
            passage.kind.as_deref(),
            Some("lake" | "pond" | "reservoir" | "basin" | "water")
        ) || !matches!((passage.downstream_km, passage.upstream_km), (Some(lo), Some(hi)) if hi > lo)
        {
            continue;
        }
        let (Some(downstream), Some(upstream)) =
            (passage.downstream_node_id, passage.upstream_node_id)
        else {
            continue;
        };
        let (Some(&start), Some(&end)) = (index.get(&downstream), index.get(&upstream)) else {
            continue;
        };
        if start >= end
            || !exists(&downstream)
            || !exists(&upstream)
            || m.source_waterbody
                .iter()
                .chain(&m.mouth_receiver)
                .any(|terminal| {
                    terminal.object_type == passage.object_type && terminal.osm_id == passage.osm_id
                })
        {
            continue;
        }
        let boundary_ways: Option<Vec<_>> = match passage.object_type.as_str() {
            "way" => ways.get(&passage.osm_id).map(|way| vec![*way]),
            "relation" => relations.get(&passage.osm_id).and_then(|relation| {
                relation
                    .members
                    .iter()
                    .filter(|member| {
                        member.kind.as_deref() == Some("way")
                            && matches!(member.role.as_deref(), None | Some("" | "outer"))
                    })
                    .map(|member| {
                        let id = member.reference.as_ref()?.as_i64()?;
                        ways.get(&id).copied()
                    })
                    .collect()
            }),
            _ => None,
        };
        let Some(boundary_ways) = boundary_ways.filter(|ways| !ways.is_empty()) else {
            continue;
        };
        let boundary_nodes: HashSet<_> = boundary_ways
            .iter()
            .flat_map(|way| way.nodes.iter().copied())
            .collect();
        if boundary_nodes.contains(&downstream) && boundary_nodes.contains(&upstream) {
            water_edges[start..end].fill(true);
        }
        passages.push((
            passage,
            downstream,
            upstream,
            start,
            end,
            boundary_ways,
            boundary_nodes,
        ));
    }
    for (passage, downstream, upstream, start, end, boundary_ways, boundary_nodes) in passages {
        let mouth_inside = start == 0 && !boundary_nodes.contains(&downstream);
        let confluence_overlap = mouth_inside
            && m.mouth_node_id == Some(downstream)
            && m.mouth_receiver.as_ref().is_some_and(|receiver| {
                receiver.object_type == "way"
                    && matches!(
                        receiver.kind.as_deref(),
                        Some("river" | "stream" | "canal" | "ditch" | "drain")
                    )
            });
        if (mouth_inside && !confluence_overlap)
            || (end == m.main_path.len() - 1 && !boundary_nodes.contains(&upstream))
        {
            continue;
        }
        let endpoints = [downstream, upstream];
        let segment = &m.main_path[start..=end];
        let tunnels = &tunnel_edges[start..end];
        let mut flowline_edges = tunnels.to_vec();
        let mut missing = Vec::new();
        // A submerged connection can cross the shoreline in the middle of
        // a tunnel. Require the actual exterior path edge, in either direction.
        for (position, outside) in [
            (start, start.checked_sub(1)),
            (end, (end + 1 < m.main_path.len()).then_some(end + 1)),
        ] {
            let node = m.main_path[position];
            let mut connected = false;
            if let Some(outside) = outside {
                let neighbour = m.main_path[outside];
                for way in main_ids.iter().filter_map(|id| ways.get(id)) {
                    let underground = crate::underground_runs::tagged_values(
                        way.tags.get("tunnel").map(|v| v.as_str()),
                        way.tags.get("covered").map(|v| v.as_str()),
                        way.tags.get("location").map(|v| v.as_str()),
                        " \t\n\r",
                    );
                    let penstock = passage.kind.as_deref() == Some("reservoir")
                        && raw::tag(&way.tags, "waterway") == "pressurised"
                        && raw::tag(&way.tags, "usage") == "penstock";
                    if !underground && !penstock {
                        continue;
                    }
                    for (i, pair) in way.nodes.windows(2).enumerate() {
                        let inward = if pair == [neighbour, node] {
                            way.nodes[i + 1..].to_vec()
                        } else if pair == [node, neighbour] {
                            way.nodes[..=i].iter().rev().copied().collect()
                        } else {
                            continue;
                        };
                        connected = true;
                        // Only the contiguous underground prefix is exempt.
                        for (offset, id) in inward.iter().skip(1).take(end - start).enumerate() {
                            let edge = if position == start {
                                offset
                            } else {
                                end - start - 1 - offset
                            };
                            let next = if position == start { edge + 1 } else { edge };
                            if *id != segment[next] {
                                break;
                            }
                            flowline_edges[edge] = true;
                        }
                    }
                }
            }
            if !connected && !boundary_nodes.contains(&node) {
                missing.push(node);
            }
        }
        let shore_covered = missing.iter().all(|node| {
            if *node == downstream {
                tunnels[0]
            } else {
                tunnels[tunnels.len() - 1]
            }
        });
        if shore_covered {
            for way in main_ids.iter().filter_map(|id| ways.get(id)) {
                if raw::tag(&way.tags, "waterway") != "flowline" || way.nodes.len() < 2 {
                    continue;
                }
                let (Some(first), Some(last)) = (
                    index.get(&way.nodes[0]),
                    index.get(way.nodes.last().unwrap()),
                ) else {
                    continue;
                };
                let (lo, hi) = (*first.min(last), *first.max(last));
                let from = lo.max(start);
                let to = hi.min(end);
                if from >= to
                    || !water_edges[lo..from].iter().all(|edge| *edge)
                    || !water_edges[to..hi].iter().all(|edge| *edge)
                {
                    continue;
                }
                let route = &m.main_path[lo..=hi];
                if way.nodes.as_ref() == route || way.nodes.iter().rev().eq(route.iter()) {
                    flowline_edges[from - start..to - start].fill(true);
                }
            }
        }
        let has_flowline = flowline_edges.into_iter().all(|covered| covered);
        let mut route_outside = None;
        if missing.is_empty() || confluence_overlap {
            if let Some((library, version)) = &r.geos_runtime {
                if geos.is_none() {
                    geos = Some(crate::geos::Context::new(library, version)?);
                }
                let target = match passage.object_type.as_str() {
                    "way" => json!({
                        "object_type":"way", "osm_id":passage.osm_id, "tags":{},
                        "node_ids":boundary_ways[0].nodes, "members":[]
                    }),
                    _ => {
                        let members: Vec<_> = relations[&passage.osm_id].members.iter().map(|m| {
                            json!({"object_type":m.kind,"reference":m.reference,"role":m.role})
                        }).collect();
                        json!({
                            "object_type":"relation", "osm_id":passage.osm_id, "tags":{},
                            "node_ids":[], "members":members
                        })
                    }
                };
                route_outside = crate::passage_polygons::route_leaves_water(
                    geos.as_ref().unwrap(),
                    target,
                    segment,
                    |id| ways.get(&id).map(|way| way.nodes.to_vec()),
                    |id| match retained {
                        Some(data) => data.get(&id).map(|n| [n.lon, n.lat]),
                        None => r.node_coordinates.get(&id).copied(),
                    },
                )
                .ok()
                .flatten();
                if !confluence_overlap && route_outside == Some(true) {
                    out.push(finding(
                        "standing_water_passage_leaves_water",
                        format!(
                            "Durchfluss durch OSM-{} {} verlässt zwischen Ein- und Auslauf die Wasserfläche",
                            passage.object_type, passage.osm_id
                        ),
                        "warning",
                        qid,
                        Some(&passage.object_type),
                        Some(passage.osm_id),
                        json!({"endpoint_node_ids":endpoints}),
                    ));
                }
            }
        }
        if confluence_overlap {
            if route_outside == Some(false) {
                let mut missing_edges: BTreeMap<_, BTreeSet<_>> = segment
                    .windows(2)
                    .zip(tunnels)
                    .filter(|(_, tunnel)| !**tunnel)
                    .map(|(pair, _)| {
                        (
                            (pair[0].min(pair[1]), pair[0].max(pair[1])),
                            BTreeSet::new(),
                        )
                    })
                    .collect();
                for id in &main_ids {
                    if let Some(way) = ways.get(id) {
                        for pair in way.nodes.windows(2) {
                            let edge = (pair[0].min(pair[1]), pair[0].max(pair[1]));
                            if raw::tag(&way.tags, "waterway") == "flowline" {
                                missing_edges.remove(&edge);
                            } else if let Some(ways) = missing_edges.get_mut(&edge) {
                                ways.insert(*id);
                            }
                        }
                    }
                }
                let way_ids: BTreeSet<_> = missing_edges.into_values().flatten().collect();
                if !way_ids.is_empty() {
                    out.push(finding(
                        "standing_water_passage_flowline",
                        format!(
                            "Der Hauptlauf liegt vor der Mündung in OSM-{} {} und ist dort nicht durchgängig als waterway=flowline erfasst. Wasserflächenumriss und Way-Tags prüfen.",
                            passage.object_type, passage.osm_id
                        ),
                        "warning", qid, Some(&passage.object_type), Some(passage.osm_id),
                        json!({"endpoint_node_ids":endpoints,"missing_boundary_node_ids":missing,"way_ids":way_ids}),
                    ));
                }
            }
            continue;
        }
        if !has_flowline {
            let message = if missing.is_empty() {
                "Im Hauptlauf fehlt ein durchgängiger waterway=flowline-Abschnitt. Abschnitt zwischen Ein- und Auslauf prüfen."
            } else {
                "Uferknoten an Ein- und Auslauf prüfen"
            };
            out.push(finding(
                "standing_water_passage_flowline",
                format!(
                    "Durchfluss durch OSM-{} {}: {message}",
                    passage.object_type, passage.osm_id
                ),
                "warning",
                qid,
                Some(&passage.object_type),
                Some(passage.osm_id),
                json!({"endpoint_node_ids":endpoints,"missing_boundary_node_ids":missing}),
            ));
        }
    }
    let mut candidates: Vec<(&str, Option<i64>, BTreeSet<i64>)> = Vec::new();
    for b in m.branches.iter().chain(&m.source_branches) {
        if let Some(name) = b
            .name
            .as_deref()
            .filter(|s| !s.is_empty() && b.waterway_type.as_deref() != Some("fish_pass"))
        {
            candidates.push((
                name,
                b.relation_id,
                if b.way_ids.is_empty() {
                    BTreeSet::from([b.way_id])
                } else {
                    b.way_ids.iter().copied().collect()
                },
            ));
        }
    }
    for o in m
        .passages
        .iter()
        .chain(m.source_waterbody.iter())
        .chain(m.mouth_receiver.iter())
    {
        let Some(name) = o.name.as_deref().filter(|s| !s.is_empty()) else {
            continue;
        };
        match o.object_type.as_str() {
            "relation" => candidates.push((name, Some(o.osm_id), BTreeSet::new())),
            "way" => candidates.push((name, None, BTreeSet::from([o.osm_id]))),
            _ => {}
        }
    }
    // Only identity-bearing memberships count: a tributary/distributary is a
    // different waterway, even when the connected parent has Wikidata.
    let identified_members: HashSet<_> = r
        .relations
        .iter()
        .filter(|rel| {
            !raw::tag(&rel.tags, "wikidata").is_empty()
                && raw::waterway(&raw::Relation {
                    id: rel.id,
                    tags: rel.tags.clone(),
                    members: Vec::new(),
                })
        })
        .flat_map(|rel| &rel.members)
        .filter(|member| {
            member.kind.as_deref() == Some("way")
                && matches!(
                    member.role.as_deref().unwrap_or(""),
                    "" | "main_stream" | "side_stream" | "anabranch"
                )
        })
        .filter_map(|member| member.reference.as_ref().and_then(Value::as_i64))
        .collect();
    let mut seen_relations = HashSet::new();
    let mut seen_ways = HashSet::new();
    for (name, relation_id, way_ids) in candidates {
        if let Some(rel) = relation_id.and_then(|id| relations.get(&id)) {
            if !seen_relations.insert(rel.id) {
                continue;
            }
            let member_ids = member_ids(rel)?;
            if member_ids.iter().any(|id| !ways.contains_key(id)) {
                continue;
            }
            let all_ids: BTreeSet<_> = way_ids.into_iter().chain(member_ids).collect();
            if !raw::tag(&rel.tags, "wikidata").is_empty()
                || all_ids
                    .iter()
                    .filter_map(|id| ways.get(id))
                    .any(|w| !raw::tag(&w.tags, "wikidata").is_empty())
            {
                continue;
            }
            out.push(finding("named_waterway_without_wikidata",format!("Benanntes Gewässer '{name}' (OSM-Relation {}) besitzt weder an der Relation noch an ihren Way-Mitgliedern wikidata=*; möglicher Wikidata-Kandidat",rel.id),"warning",qid,Some("relation"),Some(rel.id),Value::Null));
        } else {
            let loaded: Vec<_> = way_ids
                .into_iter()
                .filter(|id| ways.contains_key(id))
                .collect();
            if loaded.is_empty()
                || !seen_ways.insert(loaded.clone())
                || loaded.iter().any(|id| {
                    !raw::tag(&ways[id].tags, "wikidata").is_empty()
                        || identified_members.contains(id)
                })
            {
                continue;
            }
            let (label, kind, id, details) = if loaded.len() == 1 {
                (
                    format!("OSM-Way {}", loaded[0]),
                    Some("way"),
                    Some(loaded[0]),
                    Value::Null,
                )
            } else {
                (
                    format!("OSM-Ways {}", ids(loaded.iter().copied())),
                    None,
                    None,
                    json!({"way_ids":loaded}),
                )
            };
            out.push(finding("named_waterway_without_wikidata",format!("Benanntes Gewässer '{name}' ({label}) besitzt kein wikidata=*; möglicher Wikidata-Kandidat"),"warning",qid,kind,id,details));
        }
    }
    Ok(json!({"schema_version":1,"findings":out}))
}
// The publication adapter supplies its exact OSM selection; model/topology
// remain owned by the completed batch result. Only QA fields are copied.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DatasetRequest<'a> {
    node_ids: Vec<i64>,
    #[serde(default)]
    spring_node_ids: HashSet<i64>,
    #[serde(default)]
    node_coordinates: HashMap<i64, [f64; 2]>,
    geos_runtime: Option<(String, String)>,
    ways: Vec<Way<'a>>,
    relations: Vec<Relation>,
}
pub(crate) fn build_retained(
    dataset: Value,
    graph: &Value,
    model: &Value,
    river_id: &str,
) -> Result<Value, String> {
    let dataset = serde_json::from_value(dataset).map_err(|e| e.to_string())?;
    build_dataset(dataset, graph, model, river_id, None)
}
/// Read the exact ordered batch subset before its owner releases it.
pub(crate) fn build_native(
    data: &crate::pbf::Imported,
    graph: &Value,
    model: &Value,
    river_id: &str,
    geos_runtime: Option<(String, String)>,
) -> Result<Value, String> {
    let order = data
        .order
        .as_ref()
        .ok_or("missing native QA dataset order")?;
    // The native model owns a validated ID/coordinate index. Query it
    // directly, including for the occasional polygon crossing check.
    let dataset = DatasetRequest {
        node_ids: Vec::new(),
        node_coordinates: HashMap::new(),
        geos_runtime,
        spring_node_ids: model["main_path"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_i64)
            .filter(|id| {
                data.node_tags
                    .get(id)
                    .is_some_and(|tags| raw::tag(tags, "natural") == "spring")
            })
            .collect(),
        ways: order
            .ways
            .iter()
            .map(|id| {
                let w = &data.ways[id];
                Way {
                    key: *id,
                    nodes: Cow::Borrowed(w.nodes.as_slice()),
                    tags: Cow::Borrowed(w.tags.as_ref()),
                }
            })
            .collect(),
        relations: order
            .relations
            .iter()
            .map(|id| {
                let r = &data.relations[id];
                Relation {
                    key: *id,
                    id: r.id,
                    tags: r.tags.clone(),
                    members: r
                        .members
                        .iter()
                        .map(|m| Member {
                            kind: Some(m.kind.clone()),
                            reference: m.r#ref.map(|id| json!(id)),
                            role: m.role.clone(),
                        })
                        .collect(),
                }
            })
            .collect(),
    };
    build_dataset(dataset, graph, model, river_id, Some(&data.nodes))
}
fn build_dataset(
    dataset: DatasetRequest,
    graph: &Value,
    model: &Value,
    river_id: &str,
    retained: Option<&crate::node_store::Nodes>,
) -> Result<Value, String> {
    fn project(value: &Value, fields: &[&str]) -> Value {
        Value::Object(
            fields
                .iter()
                .map(|key| ((*key).into(), value[*key].clone()))
                .collect(),
        )
    }
    fn branches(model: &Value, field: &str, name: &str) -> Result<Vec<Branch>, String> {
        model[field]
            .as_array()
            .ok_or("invalid retained QA branches")?
            .iter()
            .map(|v| {
                let mut p = project(v, &["waterway_type", "relation_id", "way_id", "way_ids"]);
                p["name"] = v[name].clone();
                serde_json::from_value(p).map_err(|e| e.to_string())
            })
            .collect()
    }
    fn object(value: &Value, name: &str) -> Result<Object, String> {
        let mut p = project(value, &["object_type", "osm_id", "kind", "connection_kind"]);
        p["name"] = value[name].clone();
        serde_json::from_value(p).map_err(|e| e.to_string())
    }
    let optional_object = |field: &str| {
        if model[field].is_null() {
            Ok(None)
        } else {
            object(&model[field], "name").map(Some)
        }
    };
    let repairs: Vec<crate::graph::repair::Repair> = match graph.get("main_course_repairs") {
        Some(value) => serde_json::from_value(value.clone()).map_err(|e| e.to_string())?,
        None => Vec::new(),
    };
    let path: Vec<i64> =
        serde_json::from_value(model["main_path"].clone()).map_err(|e| e.to_string())?;
    let mut repaired_findings = Vec::new();
    if !repairs.is_empty() {
        let path_edges: HashSet<_> = path
            .windows(2)
            .map(|p| (p[0].min(p[1]), p[0].max(p[1])))
            .collect();
        let repairs: HashMap<_, _> = repairs
            .into_iter()
            .map(|repair| (repair.way_id, repair))
            .collect();
        let mut missing = BTreeMap::<i64, BTreeSet<i64>>::new();
        for way in &dataset.ways {
            let Some(repair) = repairs.get(&way.key) else {
                continue;
            };
            if !way
                .nodes
                .windows(2)
                .any(|p| path_edges.contains(&(p[0].min(p[1]), p[0].max(p[1]))))
            {
                continue;
            }
            if repair.unnamed {
                repaired_findings.push(finding(
                    "unnamed_waterway_gap",
                    format!(
                        "Unbenannter OSM-Way {} verbindet gleichnamige Abschnitte des Hauptlaufs.",
                        way.key
                    ),
                    "error",
                    river_id,
                    Some("way"),
                    Some(way.key),
                    json!({"relation_ids":repair.relation_id.into_iter().collect::<Vec<_>>()}),
                ));
            } else if let Some(relation_id) = repair.relation_id {
                missing.entry(relation_id).or_default().insert(way.key);
            }
        }
        for (relation_id, ways) in missing {
            let message = if ways.len() == 1 {
                format!("In Wasserweg-Relation {relation_id} fehlt ein gleichnamiger Weg des Hauptlaufs.")
            } else {
                format!("In Wasserweg-Relation {relation_id} fehlen {} gleichnamige Wege des Hauptlaufs.", ways.len())
            };
            repaired_findings.push(finding(
                "incomplete_waterway_relation",
                message,
                "error",
                river_id,
                Some("relation"),
                Some(relation_id),
                json!({"relation_ids":[relation_id], "way_ids":ways}),
            ));
        }
    }
    let mut result = build_with_nodes(
        Request {
            schema_version: 46,
            node_ids: dataset.node_ids,
            spring_node_ids: dataset.spring_node_ids,
            node_coordinates: dataset.node_coordinates,
            geos_runtime: dataset.geos_runtime,
            ways: dataset.ways,
            relations: dataset.relations,
            main_way_ids: serde_json::from_value(graph["main_way_ids"].clone())
                .map_err(|e| e.to_string())?,
            main_edges: serde_json::from_value(graph["main_edge_keys"].clone())
                .map_err(|e| e.to_string())?,
            model: Model {
                wikidata_id: river_id.into(),
                mouth_node_id: serde_json::from_value(model["mouth_node_id"].clone())
                    .map_err(|e| e.to_string())?,
                main_path: path,
                branches: branches(model, "branches", "label")?,
                source_branches: branches(model, "source_branches", "name")?,
                passages: model["passages"]
                    .as_array()
                    .ok_or("invalid retained QA passages")?
                    .iter()
                    .map(|v| {
                        let mut p = project(
                            v,
                            &[
                                "object_type",
                                "osm_id",
                                "kind",
                                "downstream_node_id",
                                "upstream_node_id",
                                "downstream_km",
                                "upstream_km",
                            ],
                        );
                        p["name"] = v["label"].clone();
                        serde_json::from_value(p).map_err(|e| e.to_string())
                    })
                    .collect::<Result<_, _>>()?,
                source_waterbody: optional_object("source_waterbody")?,
                mouth_receiver: optional_object("mouth_receiver")?,
                metadata: Value::Object(
                    [
                        "unresolved_side_stream_components",
                        "terminal_connection_diagnostics",
                        "incomplete_side_stream_paths",
                    ]
                    .iter()
                    .filter_map(|key| {
                        model["metadata"]
                            .get(*key)
                            .map(|v| ((*key).into(), v.clone()))
                    })
                    .collect(),
                ),
            },
        },
        retained,
    )?;
    result["findings"]
        .as_array_mut()
        .ok_or("invalid model QA findings")?
        .extend(repaired_findings);
    Ok(result)
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tidal_tags_warn_for_main_ways_and_relations_at_an_inland_mouth() {
        let mut input = json!({
            "schema_version":46, "node_ids":[10,11,12],
            "ways":[{"key":20,"nodes":[11,10],"tags":{"waterway":"stream","tidal":"no"}},
                    {"key":22,"nodes":[12,11],"tags":{"waterway":"stream","tidal":"yes"}},
                    {"key":30,"nodes":[10,12],"tags":{"waterway":"river"}}],
            "relations":[{"key":21,"id":21,"tags":{"type":"waterway","waterway":"stream","tidal":"yes"},
                          "members":[{"kind":"way","reference":20,"role":"main_stream"}]}],
            "main_way_ids":[20], "main_edges":[[10,11]],
            "model":{"wikidata_id":"R21","main_path":[10,11],"mouth_node_id":10,
                "mouth_receiver":{"object_type":"way","osm_id":30,"name":"Main","kind":"river"},
                "branches":[],"source_branches":[],"passages":[],"metadata":{}}
        });
        let findings = |input: &Value| {
            build(serde_json::from_value(input.clone()).unwrap()).unwrap()["findings"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|f| f["code"] == "tidal_tag_at_inland_mouth")
                .cloned()
                .collect::<Vec<_>>()
        };
        let warnings = findings(&input);
        assert_eq!(warnings.len(), 2);
        assert_eq!(warnings[0]["osm_id"], 21);
        assert_eq!(warnings[1]["osm_id"], 20);
        assert_eq!(warnings[1]["details"]["tidal"], "no");
        assert!(warnings.iter().all(|f| f["severity"] == "warning"));
        input["ways"][0]["tags"]["tidal"] = json!("intermittent");
        assert_eq!(findings(&input)[1]["details"]["tidal"], "intermittent");
        input["ways"][2]["tags"]["tidal"] = json!("yes");
        assert!(findings(&input).is_empty());
        input["ways"][2]["tags"]
            .as_object_mut()
            .unwrap()
            .remove("tidal");
        input["model"]["mouth_receiver"]["connection_kind"] = json!("continuation");
        assert!(findings(&input).is_empty());
        input["model"]["mouth_receiver"]["connection_kind"] = Value::Null;
        input["model"]["mouth_receiver"]["kind"] = json!("sea");
        assert!(findings(&input).is_empty());
        input["model"]["mouth_receiver"] = Value::Null;
        assert!(findings(&input).is_empty());
    }

    #[test]
    fn relation_destination_checks_the_receivers_primary_and_alternate_names() {
        let mut request = json!({
            "schema_version": 46, "node_ids": [10, 11],
            "ways": [{"key":20,"nodes":[11,10],"tags":{"waterway":"stream"}}],
            "relations": [
                {"key":21,"id":21,"tags":{"type":"waterway","waterway":"stream","destination":"Main"},
                 "members":[{"kind":"way","reference":20,"role":"main_stream"}]},
                {"key":30,"id":30,"tags":{"type":"waterway","waterway":"river","wikidata":"Q1670",
                    "name":"Main","alt_name":"Moenus;Mayn","name:fr":"Le Main","name:source":"Survey"},"members":[]}
            ],
            "main_way_ids":[20], "main_edges":[[10,11]],
            "model":{"wikidata_id":"R21","main_path":[10,11],"mouth_node_id":10,
                "mouth_receiver":{"object_type":"relation","osm_id":30,"name":"Main"},
                "branches":[],"source_branches":[],"passages":[],"metadata":{}}
        });
        let destinations = |input: &Value| {
            build(serde_json::from_value(input.clone()).unwrap()).unwrap()["findings"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|finding| {
                    finding["code"]
                        .as_str()
                        .unwrap()
                        .starts_with("relation_destination_")
                })
                .cloned()
                .collect::<Vec<_>>()
        };
        for (destination, expected) in [
            (" Main ", None),
            ("", None),
            ("Mayn", Some(("relation_destination_alias", "warning"))),
            ("Le Main", Some(("relation_destination_alias", "warning"))),
            ("Survey", Some(("relation_destination_mismatch", "error"))),
            ("Rhein", Some(("relation_destination_mismatch", "error"))),
        ] {
            request["relations"][0]["tags"]["destination"] = json!(destination);
            let findings = destinations(&request);
            if let Some((code, severity)) = expected {
                assert_eq!(findings.len(), 1);
                assert_eq!(findings[0]["code"], code);
                assert_eq!(findings[0]["severity"], severity);
                assert_eq!(findings[0]["osm_id"], 21);
                assert_eq!(findings[0]["details"]["expected_destination"], "Main");
            } else {
                assert!(findings.is_empty());
            }
        }
        request["model"]["mouth_receiver"] = Value::Null;
        assert!(destinations(&request).is_empty());
    }

    #[test]
    fn missing_mouth_receiver_is_error_at_the_main_path_end() {
        let mut request = json!({
            "schema_version": 46,
            "node_ids": [10, 11],
            "ways": [{"key":20,"nodes":[11,10],"tags":{"waterway":"stream"}}],
            "relations": [],
            "main_way_ids": [20],
            "main_edges": [[10, 11]],
            "model": {
                "wikidata_id": "W20",
                "main_path": [10, 11],
                "mouth_node_id": 10,
                "mouth_receiver": null,
                "branches": [],
                "source_branches": [],
                "passages": [],
                "metadata": {}
            }
        });
        let qa = |input: &Value| build(serde_json::from_value(input.clone()).unwrap()).unwrap();
        let result = qa(&request);
        let findings = result["findings"].as_array().unwrap();
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0]["code"], "missing_mouth_receiver");
        assert_eq!(findings[0]["severity"], "error");
        assert_eq!(findings[0]["object_type"], "node");
        assert_eq!(findings[0]["osm_id"], 10);

        for (object_type, kind) in [("way", "river"), ("relation", "lake")] {
            request["model"]["mouth_receiver"] =
                json!({"object_type":object_type,"osm_id":30,"kind":kind});
            assert_eq!(qa(&request)["findings"], json!([]), "{kind}");
        }

        for name in [Value::Null, json!(""), json!("  "), json!("Nordsee")] {
            request["model"]["mouth_receiver"] =
                json!({"object_type":"relation","osm_id":30,"kind":"sea","name":name});
            let result = qa(&request);
            let findings = result["findings"].as_array().unwrap();
            if name == json!("Nordsee") {
                assert!(findings.is_empty());
            } else {
                assert_eq!(findings.len(), 1);
                assert_eq!(findings[0]["code"], "unnamed_sea_mouth_receiver");
                assert_eq!(findings[0]["severity"], "error");
                assert_eq!(findings[0]["object_type"], "relation");
                assert_eq!(findings[0]["osm_id"], 30);
                assert_eq!(findings[0]["details"]["mouth_node_id"], 10);
            }
        }

        request["model"]["mouth_receiver"] = Value::Null;
        request["model"]["mouth_node_id"] = json!(11);
        assert_eq!(qa(&request)["findings"], json!([]));
    }
}
