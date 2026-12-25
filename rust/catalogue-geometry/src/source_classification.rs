//! Named source formations and source descriptions, preserving Python ordering.
use crate::raw::Tags;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Object {
    id: i64,
    tags: Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Branch {
    way_id: i64,
    kind: String,
    label: Option<String>,
    junction_node_id: i64,
    rejoin_node_id: Option<i64>,
    transfer_role: Option<String>,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    waterway_type: Option<String>,
    side: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FormationRequest {
    schema_version: u32,
    source_node_id: i64,
    river_name: String,
    wikidata_id: Option<String>,
    casefold: HashMap<char, String>,
    ways: Vec<Object>,
    relations: Vec<Object>,
    branches: Vec<Branch>,
}
#[derive(Serialize)]
struct SourceBranch {
    name: String,
    way_id: i64,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    wikidata_id: Option<String>,
    destination: Option<String>,
    waterway_type: Option<String>,
    side: Option<String>,
}
#[derive(Serialize)]
struct Row {
    name: String,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    wikidata_id: Option<String>,
    destination: Option<String>,
}
#[derive(Hash, Eq, PartialEq)]
enum Identity {
    Relation(i64),
    Name(String),
}
struct Group {
    branch: SourceBranch,
    folded: String,
    ways: BTreeSet<i64>,
    consumed: BTreeSet<i64>,
}
fn fold(name: &str, table: &HashMap<char, String>) -> String {
    let mut result = String::new();
    for ch in name.chars() {
        if let Some(s) = table.get(&ch) {
            result.push_str(s);
        } else {
            result.push(ch);
        }
    }
    result
}
fn nonempty(value: Option<&crate::raw::TagText>) -> Option<String> {
    value.filter(|v| !v.is_empty()).map(ToString::to_string)
}
fn index(objects: Vec<Object>) -> Result<HashMap<i64, Tags>, String> {
    let mut index = HashMap::new();
    for object in objects {
        if index.insert(object.id, object.tags).is_some() {
            return Err("duplicate source metadata object".into());
        }
    }
    Ok(index)
}
fn side(value: Option<&str>) -> u8 {
    match value {
        Some("left") => 0,
        Some("right") => 2,
        _ => 1,
    }
}
fn formation(r: FormationRequest, data: Option<&crate::pbf::Imported>) -> Result<Value, String> {
    if r.schema_version != 20 {
        return Err("unsupported source formation schema_version".into());
    }
    let ways = index(r.ways)?;
    let relations = index(r.relations)?;
    let way_tags = |id: &i64| match data {
        Some(data) => data.ways.get(id).map(|w| w.tags.as_ref()),
        None => ways.get(id),
    };
    let relation_tags = |id: &i64| match data {
        Some(data) => data.relations.get(id).map(|r| &r.tags),
        None => relations.get(id),
    };
    let river_name = fold(&r.river_name, &r.casefold);
    let mut groups: Vec<Group> = Vec::new();
    let mut identities = HashMap::new();
    let mut continuation = false;
    for b in r.branches {
        if !(b.kind == "tributary"
            || (b.kind == "transfer" && b.transfer_role.as_deref() == Some("destination")))
            || b.junction_node_id != r.source_node_id
            || b.rejoin_node_id.is_some()
        {
            continue;
        }
        let tags = b.relation_id.and_then(|id| relation_tags(&id));
        let ids: BTreeSet<_> = if b.way_ids.is_empty() {
            [b.way_id].into_iter().collect()
        } else {
            b.way_ids.into_iter().collect()
        };
        let wikidata = nonempty(tags.and_then(|t| t.get("wikidata"))).or_else(|| {
            ids.iter()
                .find_map(|id| nonempty(way_tags(id).and_then(|t| t.get("wikidata"))))
        });
        let folded = b.label.as_deref().map(|s| fold(s, &r.casefold));
        // Option equality deliberately preserves Python's None == None contract.
        if wikidata == r.wikidata_id
            || b.label
                .as_ref()
                .is_some_and(|s| !s.is_empty() && folded.as_ref() == Some(&river_name))
        {
            continuation = true;
            continue;
        }
        let Some(name) = b.label.filter(|s| !s.is_empty()) else {
            continue;
        };
        let folded = folded.unwrap();
        let identity = b
            .relation_id
            .map(Identity::Relation)
            .unwrap_or_else(|| Identity::Name(folded.clone()));
        let next_index = groups.len();
        let i = *identities.entry(identity).or_insert(next_index);
        if i == next_index {
            groups.push(Group {
                branch: SourceBranch {
                    name,
                    way_id: b.way_id,
                    way_ids: Vec::new(),
                    relation_id: b.relation_id,
                    wikidata_id: wikidata,
                    destination: tags
                        .and_then(|t| t.get("destination"))
                        .map(ToString::to_string),
                    waterway_type: nonempty(tags.and_then(|t| t.get("waterway")))
                        .or(b.waterway_type),
                    side: b.side,
                },
                folded,
                ways: BTreeSet::new(),
                consumed: BTreeSet::new(),
            });
        }
        groups[i].ways.extend(ids);
        groups[i].consumed.insert(b.way_id);
    }
    let rows: Vec<_> = groups
        .iter()
        .map(|g| Row {
            name: g.branch.name.clone(),
            way_ids: g.ways.iter().copied().collect(),
            relation_id: g.branch.relation_id,
            wikidata_id: g.branch.wikidata_id.clone(),
            destination: g.branch.destination.clone(),
        })
        .collect();
    let names: HashSet<_> = groups.iter().map(|g| &g.folded).collect();
    if continuation || groups.len() < 2 || names.len() < 2 {
        return Ok(
            json!({"schema_version":1,"source_branches":[],"consumed_way_ids":[],"candidates":rows,
            "rejected_reason":if continuation { Some("target_continuation") } else { None }}),
        );
    }
    groups.sort_by(|a, b| {
        (side(a.branch.side.as_deref()), &a.folded, a.branch.way_id).cmp(&(
            side(b.branch.side.as_deref()),
            &b.folded,
            b.branch.way_id,
        ))
    });
    let consumed: BTreeSet<_> = groups
        .iter()
        .flat_map(|g| g.consumed.iter().copied())
        .collect();
    let branches: Vec<_> = groups
        .into_iter()
        .map(|mut g| {
            g.branch.way_ids = g.ways.into_iter().collect();
            g.branch
        })
        .collect();
    Ok(
        json!({"schema_version":1,"source_branches":branches,"consumed_way_ids":consumed,"candidates":rows,"rejected_reason":null}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Area {
    object_type: String,
    osm_id: i64,
    name: Option<String>,
    kind: Option<String>,
    wikidata_id: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct DescriptionRequest {
    schema_version: u32,
    source_node_id: i64,
    node_tags: Tags,
    source_waterbody: Option<Area>,
    has_source_branches: bool,
}
#[derive(Serialize)]
struct Source {
    kind: String,
    object_type: String,
    osm_id: i64,
    name: Option<String>,
    subtype: Option<String>,
    wikidata_id: Option<String>,
}
fn description(r: DescriptionRequest) -> Result<Value, String> {
    if r.schema_version != 21 {
        return Err("unsupported source description schema_version".into());
    }
    let source = if r.has_source_branches {
        Source {
            kind: "confluence".into(),
            object_type: "node".into(),
            osm_id: r.source_node_id,
            name: None,
            subtype: None,
            wikidata_id: None,
        }
    } else if let Some(area) = r.source_waterbody {
        Source {
            kind: "source_area".into(),
            object_type: area.object_type,
            osm_id: area.osm_id,
            name: area.name,
            subtype: area.kind,
            wikidata_id: area.wikidata_id,
        }
    } else {
        let natural = r.node_tags.get("natural").map(|v| v.as_str());
        let (kind, subtype) = if matches!(natural, Some("spring" | "hot_spring")) {
            (
                "spring",
                nonempty(r.node_tags.get("spring:type")).or_else(|| natural.map(str::to_owned)),
            )
        } else if nonempty(r.node_tags.get("name")).is_some() {
            ("named_source", None)
        } else {
            ("point", None)
        };
        Source {
            kind: kind.into(),
            object_type: "node".into(),
            osm_id: r.source_node_id,
            name: r.node_tags.get("name").map(ToString::to_string),
            subtype,
            wikidata_id: r.node_tags.get("wikidata").map(ToString::to_string),
        }
    };
    Ok(json!({"schema_version":1,"source":source}))
}
pub(crate) fn retained_formation(
    data: &crate::pbf::Imported,
    request: Value,
) -> Result<Value, String> {
    let r = serde_json::from_value(request)
        .map_err(|e| format!("invalid source formation request: {e}"))?;
    formation(r, Some(data))
}

pub fn run_formation() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid source formation request: {e}"))?;
    formation(r, None)
}
pub fn run_description() -> Result<Value, String> {
    let r = crate::worker_protocol::read_request()
        .map_err(|e| format!("invalid source description request: {e}"))?;
    description(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_formation_matches_request_for_relation_and_way_metadata() {
        let mut request = json!({
            "schema_version":20, "source_node_id":1, "river_name":"Ziel",
            "wikidata_id":"Q1", "casefold":{},
            "ways":[{"id":10,"tags":{"wikidata":"Q10"}},{"id":11,"tags":{"wikidata":"Q11"}}],
            "relations":[{"id":20,"tags":{"wikidata":"Q20","destination":"Ziel","waterway":"stream"}}],
            "branches":[
                {"way_id":10,"kind":"tributary","label":"A","junction_node_id":1,"way_ids":[],"relation_id":20},
                {"way_id":11,"kind":"tributary","label":"B","junction_node_id":1,"way_ids":[11,99]}
            ]
        });
        let input: FormationRequest = serde_json::from_value(request.clone()).unwrap();
        let data = crate::pbf::Imported {
            nodes: Default::default(),
            node_tags: Default::default(),
            tag_orders: None,
            order: None,
            ways: input
                .ways
                .into_iter()
                .map(|w| {
                    (
                        w.id,
                        crate::raw::RawWay {
                            id: w.id,
                            tags: w.tags.into(),
                            nodes: Vec::new().into(),
                            name_key: Default::default(),
                        },
                    )
                })
                .collect(),
            relations: input
                .relations
                .into_iter()
                .map(|r| {
                    (
                        r.id,
                        crate::raw::Relation {
                            id: r.id,
                            tags: r.tags,
                            members: Vec::new(),
                        },
                    )
                })
                .collect(),
        };
        for target in ["Q1", "Q11"] {
            request["wikidata_id"] = json!(target);
            let expected =
                formation(serde_json::from_value(request.clone()).unwrap(), None).unwrap();
            let mut retained = request.clone();
            retained["ways"] = json!([]);
            retained["relations"] = json!([]);
            assert_eq!(retained_formation(&data, retained).unwrap(), expected);
            if target == "Q1" {
                assert_eq!(expected["source_branches"][0]["wikidata_id"], "Q20");
                assert_eq!(expected["source_branches"][1]["wikidata_id"], "Q11");
            } else {
                assert_eq!(expected["rejected_reason"], "target_continuation");
            }
        }
    }

    #[test]
    fn unicode_folding_expands_without_trimming() {
        let table = HashMap::from([('ß', "ss".into()), ('İ', "i\u{307}".into())]);
        assert_eq!(fold(" ßİ ", &table), " ssi\u{307} ");
    }
    #[test]
    fn confluence_precedes_area_and_spring() {
        let req=serde_json::from_value(json!({"schema_version":21,"source_node_id":7,
            "node_tags":{"natural":"spring"},"has_source_branches":true,
            "source_waterbody":{"object_type":"way","osm_id":9,"name":"See","kind":"lake","wikidata_id":null}})).unwrap();
        let result = description(req).unwrap();
        assert_eq!(result["source"]["kind"], "confluence");
        assert_eq!(result["source"]["osm_id"], 7);
        assert_eq!(result["source"]["name"], Value::Null);
    }
}
