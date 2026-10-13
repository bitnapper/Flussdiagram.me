//! Side-network relation ranking, complete-route membership and metadata.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{self, BufReader};
type Tags = HashMap<String, String>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    tags: Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    index_reference: Option<i64>,
    direct_reference: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: Tags,
    members: Vec<Member>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edge {
    a: i64,
    b: i64,
    way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Path {
    nodes: Vec<i64>,
    alternatives: Vec<Vec<i64>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Index {
    way_id: i64,
    relation_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    paths: Vec<Path>,
    edges: Vec<Edge>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    relation_index: Option<Vec<Index>>,
    river_name: String,
}
fn truth(v: Option<&String>) -> bool {
    v.is_some_and(|s| !s.is_empty())
}
fn ways_for(
    nodes: &[i64],
    edges: &HashMap<(i64, i64), BTreeSet<i64>>,
) -> Result<BTreeSet<i64>, String> {
    if nodes.len() < 2 {
        return Err("side route needs two nodes".into());
    }
    let mut result = BTreeSet::new();
    for w in nodes.windows(2) {
        result.extend(edges.get(&(w[0], w[1])).ok_or("missing side edge")?);
    }
    Ok(result)
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 28 || r.paths.is_empty() {
        return Err("invalid side metadata schema".into());
    }
    let mut edges = HashMap::new();
    for e in r.edges {
        let ids: BTreeSet<_> = e.way_ids.iter().copied().collect();
        if ids.is_empty() || ids.len() != e.way_ids.len() || edges.insert((e.a, e.b), ids).is_some()
        {
            return Err("invalid or duplicate edge".into());
        }
    }
    let mut ways = HashMap::new();
    for w in r.ways {
        if ways.insert(w.id, w.tags).is_some() {
            return Err("duplicate way".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate relation".into());
        }
    }
    let mut index: HashMap<i64, Vec<i64>> = HashMap::new();
    if let Some(entries) = r.relation_index {
        for e in entries {
            if e.relation_ids.iter().any(|id| !relations.contains_key(id))
                || index.insert(e.way_id, e.relation_ids).is_some()
            {
                return Err("invalid relation index".into());
            }
        }
    } else {
        for rel in relations.values() {
            if rel.tags.get("type").map(String::as_str) != Some("waterway")
                && !rel.tags.contains_key("waterway")
            {
                continue;
            }
            let refs: HashSet<_> = rel
                .members
                .iter()
                .filter(|m| m.object_type.as_deref() == Some("way"))
                .filter_map(|m| m.index_reference)
                .collect();
            for id in refs {
                index.entry(id).or_default().push(rel.id);
            }
        }
    }
    let path_ids = r
        .paths
        .iter()
        .map(|p| ways_for(&p.nodes, &edges))
        .collect::<Result<Vec<_>, _>>()?;
    let outlet_ids = r
        .paths
        .iter()
        .map(|p| {
            edges
                .get(&(p.nodes[0], p.nodes[1]))
                .cloned()
                .ok_or("missing outlet edge")
        })
        .collect::<Result<Vec<_>, _>>()?;
    let all_outlets: BTreeSet<_> = outlet_ids.iter().flatten().copied().collect();
    let targets: HashSet<_> = all_outlets
        .iter()
        .filter_map(|id| {
            ways.get(id)
                .and_then(|t| t.get("wikidata"))
                .filter(|s| !s.is_empty())
                .cloned()
        })
        .collect();
    let mut counts: HashMap<i64, usize> = HashMap::new();
    for id in &all_outlets {
        for rid in index.get(id).into_iter().flatten() {
            *counts.entry(*rid).or_default() += 1;
        }
    }
    let relation_id = counts
        .into_iter()
        .min_by_key(|(id, count)| {
            let rel = &relations[id];
            let q = rel.tags.get("wikidata");
            (
                !q.is_some_and(|s| targets.contains(s)),
                !truth(q),
                std::cmp::Reverse(*count),
                !truth(rel.tags.get("name")),
                *id,
            )
        })
        .map(|(id, _)| id);
    let rel = relation_id.map(|id| &relations[&id]);
    let has_members = rel.is_some_and(|rel| {
        rel.members
            .iter()
            .any(|m| m.object_type.as_deref() == Some("way"))
    });
    let member_ids: BTreeSet<_> = rel
        .into_iter()
        .flat_map(|rel| {
            rel.members
                .iter()
                .filter(|m| m.object_type.as_deref() == Some("way"))
                .filter_map(|m| m.direct_reference)
        })
        .collect();
    let selected: Vec<_> = (0..r.paths.len())
        .filter(|i| !has_members || path_ids[*i].is_subset(&member_ids))
        .collect();
    let primary: BTreeSet<_> = selected
        .iter()
        .flat_map(|i| path_ids[*i].iter().copied())
        .collect();
    let outlets: BTreeSet<_> = selected
        .iter()
        .flat_map(|i| outlet_ids[*i].iter().copied())
        .collect();
    let mut alternatives = vec![];
    let mut used = primary.clone();
    for &i in &selected {
        for (j, route) in r.paths[i].alternatives.iter().enumerate() {
            let ids = ways_for(route, &edges)?;
            if (has_members && !ids.is_subset(&member_ids))
                || (!has_members && !ids.is_subset(&primary))
            {
                continue;
            }
            alternatives.push([i, j]);
            used.extend(ids);
        }
    }
    for id in &used {
        if !ways.contains_key(id) {
            return Err("unknown path Way".into());
        }
    }
    let identity = outlets.iter().any(|id| {
        ways.get(id)
            .is_some_and(|t| truth(t.get("wikidata")) || truth(t.get("name")))
    });
    let published = !selected.is_empty() && (rel.is_some() || identity || used.len() <= 1);
    let metadata = if published {
        let tags = rel.map(|rel| &rel.tags);
        let relation_name = tags.and_then(|t| t.get("name"));
        let way_name = outlets.iter().find_map(|id| {
            ways.get(id)
                .and_then(|t| t.get("name"))
                .filter(|s| !s.is_empty())
        });
        let name = relation_name.filter(|s| !s.is_empty()).or(way_name);
        let kind = used
            .iter()
            .find_map(|id| {
                ways[id]
                    .get("waterway")
                    .filter(|s| s.as_str() == "fish_pass")
            })
            .or_else(|| {
                tags.and_then(|t| t.get("waterway"))
                    .filter(|s| !s.is_empty())
            })
            .or_else(|| {
                used.iter()
                    .find_map(|id| ways[id].get("waterway").filter(|s| !s.is_empty()))
            });
        let reference = tags
            .and_then(|t| t.get("ref"))
            .filter(|s| !s.is_empty())
            .or_else(|| {
                used.iter()
                    .find_map(|id| ways[id].get("ref").filter(|s| !s.is_empty()))
            });
        let qid = tags
            .and_then(|t| t.get("wikidata"))
            .filter(|s| !s.is_empty())
            .or_else(|| {
                used.iter()
                    .find_map(|id| ways[id].get("wikidata").filter(|s| !s.is_empty()))
            });
        json!({"label":name.filter(|s|s.as_str()!=r.river_name),"name_source":if truth(relation_name){Some("relation")}else if way_name.is_some(){Some("way")}else{None},"waterway_type":kind,"ref":reference,"wikidata_id":qid})
    } else {
        Value::Null
    };
    Ok(
        json!({"schema_version":1,"relation_id":relation_id,"path_indices":selected,"alternative_indices":alternatives,"way_ids":used,"outlet_way_ids":outlets,"published":published,"metadata":metadata}),
    )
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin())).map_err(|e| e.to_string())?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn anonymous_routes_are_consumed_before_publication_veto() {
        let r=serde_json::from_value(json!({"schema_version":28,"river_name":"Main","paths":[{"nodes":[1,2,3],"alternatives":[]}],"edges":[{"a":1,"b":2,"way_ids":[10]},{"a":2,"b":3,"way_ids":[20]}],"ways":[{"id":10,"tags":{}},{"id":20,"tags":{"name":"Inner"}}],"relations":[],"relation_index":[]})).unwrap();
        let v = build(r).unwrap();
        assert_eq!(v["way_ids"], json!([10, 20]));
        assert_eq!(v["published"], false);
    }
}
