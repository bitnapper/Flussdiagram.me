//! Directed endpoint receiver/continuation selection, after standing-area choice.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{self, BufReader};
type Tags = HashMap<String, String>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    tags: Tags,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<i64>,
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
struct IndexEntry {
    way_id: i64,
    relation_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RiverId {
    way_id: i64,
    river_id: Option<String>,
}
#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Mode {
    Mouth,
    Source,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: Mode,
    path: Vec<i64>,
    main_way_ids: Vec<i64>,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    relation_index: Option<Vec<IndexEntry>>,
    way_river_ids: Vec<RiverId>,
}
#[derive(Serialize)]
struct Receiver {
    object_type: &'static str,
    osm_id: i64,
    name: Option<String>,
    kind: Option<String>,
    bank: Option<&'static str>,
    wikidata_id: Option<String>,
    flow_direction: Option<String>,
    connection_kind: Option<&'static str>,
    river_id: Option<String>,
    metadata_relation_id: Option<i64>,
}
fn get<'a>(t: &'a Tags, k: &str) -> Option<&'a str> {
    t.get(k).map(String::as_str)
}
fn truth(v: Option<&str>) -> bool {
    v.is_some_and(|s| !s.is_empty())
}
fn or(a: Option<&str>, b: Option<&str>) -> Option<String> {
    if truth(a) {
        a.map(str::to_owned)
    } else {
        b.map(str::to_owned)
    }
}
fn kind(t: &Tags) -> Option<String> {
    if get(t, "natural") == Some("coastline") {
        Some("sea".into())
    } else if get(t, "natural") == Some("water") {
        Some(
            get(t, "water")
                .filter(|s| !s.is_empty())
                .unwrap_or("water")
                .into(),
        )
    } else {
        get(t, "water")
            .filter(|s| !s.is_empty())
            .or_else(|| get(t, "waterway").filter(|s| !s.is_empty()))
            .map(str::to_owned)
    }
}
fn flowing(t: &Tags, main: bool) -> bool {
    matches!(
        get(t, "waterway"),
        Some(
            "river"
                | "stream"
                | "canal"
                | "drain"
                | "ditch"
                | "tidal_channel"
                | "fairway"
                | "fish_pass"
                | "wadi"
                | "flowline"
        )
    ) || (main && get(t, "waterway") == Some("pressurised"))
}
fn relation_for<'a>(
    w: &Way,
    index: &HashMap<i64, Vec<i64>>,
    relations: &HashMap<i64, &'a Relation>,
) -> Option<&'a Relation> {
    let mut counts: HashMap<i64, usize> = HashMap::new();
    for id in index.get(&w.id).into_iter().flatten() {
        *counts.entry(*id).or_default() += 1;
    }
    counts
        .into_iter()
        .min_by_key(|(id, count)| {
            let r = relations[id];
            let q = get(&r.tags, "wikidata");
            (
                !(truth(get(&w.tags, "wikidata")) && q == get(&w.tags, "wikidata")),
                !truth(q),
                std::cmp::Reverse(*count),
                !truth(get(&r.tags, "name")),
                *id,
            )
        })
        .map(|(id, _)| relations[&id])
}
fn bank(
    mouth: i64,
    upstream: i64,
    w: &Way,
    nodes: &HashMap<i64, Node>,
) -> Result<Option<&'static str>, String> {
    let Some(i) = w.nodes.iter().position(|n| *n == mouth) else {
        return Ok(None);
    };
    let Some(down) = w.nodes.get(i + 1).and_then(|n| nodes.get(n)) else {
        return Ok(None);
    };
    let Some(up) = nodes.get(&upstream) else {
        return Ok(None);
    };
    let m = nodes
        .get(&mouth)
        .ok_or("missing mouth node for receiver bank")?;
    // Match Python radians multiplication and the original operation order.
    let scale = (m.lat * (std::f64::consts::PI / 180.0)).cos();
    let flow_x = (down.lon - m.lon) * scale;
    let flow_y = down.lat - m.lat;
    let target_x = (up.lon - m.lon) * scale;
    let target_y = up.lat - m.lat;
    let cross = flow_x * target_y - flow_y * target_x;
    Ok(if cross.abs() < 1e-15 {
        None
    } else if cross > 0.0 {
        Some("left")
    } else {
        Some("right")
    })
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 22 || r.path.is_empty() {
        return Err("invalid endpoint connections schema or empty path".into());
    }
    if r.main_way_ids.windows(2).any(|w| w[0] >= w[1]) {
        return Err("main way IDs must be sorted and unique".into());
    }
    let main: HashSet<_> = r.main_way_ids.into_iter().collect();
    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid or duplicate endpoint node".into());
        }
    }
    let mut ways = HashMap::new();
    for w in &r.ways {
        if ways.insert(w.id, w).is_some() {
            return Err("duplicate endpoint way".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in &r.relations {
        if rel
            .members
            .iter()
            .any(|m| m.direct_reference.is_some() && m.direct_reference != m.reference)
        {
            return Err("inconsistent direct member reference".into());
        }
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate endpoint relation".into());
        }
    }
    let mut index: HashMap<i64, Vec<i64>> = HashMap::new();
    if let Some(entries) = r.relation_index {
        for e in entries {
            if e.relation_ids.iter().any(|id| !relations.contains_key(id))
                || index.insert(e.way_id, e.relation_ids).is_some()
            {
                return Err("invalid endpoint relation index".into());
            }
        }
    } else {
        for rel in &r.relations {
            if get(&rel.tags, "type") != Some("waterway") && !rel.tags.contains_key("waterway") {
                continue;
            }
            let ids: HashSet<_> = rel
                .members
                .iter()
                .filter(|m| m.object_type.as_deref() == Some("way"))
                .filter_map(|m| m.reference)
                .collect();
            for id in ids {
                index.entry(id).or_default().push(rel.id);
            }
        }
    }
    let mut river_ids = HashMap::new();
    for id in r.way_river_ids {
        if river_ids.insert(id.way_id, id.river_id).is_some() {
            return Err("duplicate endpoint river ID".into());
        }
    }
    let empty = Tags::new();
    let receiver = if r.mode == Mode::Source {
        let source = *r.path.last().unwrap();
        let external: Vec<_> = r
            .ways
            .iter()
            .filter(|w| {
                !main.contains(&w.id) && w.nodes.contains(&source) && flowing(&w.tags, true)
            })
            .collect();
        if external.len() != 1 {
            None
        } else {
            let w = external[0];
            if w.nodes.len() < 2
                || w.nodes.last() != Some(&source)
                || w.nodes.iter().filter(|n| **n == source).count() != 1
            {
                None
            } else {
                let rel = relation_for(w, &index, &relations);
                let tags = rel.map_or(&empty, |r| &r.tags);
                let q = or(get(tags, "wikidata"), get(&w.tags, "wikidata"));
                let rid = if truth(q.as_deref()) {
                    q.clone()
                } else if let Some(rel) = rel {
                    Some(format!("R{}", rel.id))
                } else {
                    river_ids.get(&w.id).cloned().flatten()
                };
                Some(Receiver {
                    object_type: "way",
                    osm_id: w.id,
                    name: or(get(&w.tags, "name"), get(tags, "name")),
                    kind: kind(&w.tags).or_else(|| kind(tags)),
                    bank: None,
                    wikidata_id: q,
                    flow_direction: None,
                    connection_kind: Some("continuation"),
                    river_id: rid,
                    metadata_relation_id: rel.map(|r| r.id),
                })
            }
        }
    } else {
        let mouth = r.path[0];
        let upstream = r.path.get(1).copied();
        let mut candidates = Vec::new();
        let external: HashSet<_> = r
            .ways
            .iter()
            .filter(|w| !main.contains(&w.id) && w.nodes.contains(&mouth) && flowing(&w.tags, true))
            .map(|w| w.id)
            .collect();
        for w in &r.ways {
            if main.contains(&w.id) {
                continue;
            }
            let Some(i) = w.nodes.iter().position(|n| *n == mouth) else {
                continue;
            };
            let rel = relation_for(w, &index, &relations);
            let tags = rel.map_or(&empty, |r| &r.tags);
            let k = kind(&w.tags).or_else(|| kind(tags));
            if k.is_none() {
                continue;
            }
            let down = flowing(&w.tags, false) && i + 1 < w.nodes.len();
            if !down
                && get(&w.tags, "natural") != Some("water")
                && !truth(get(&w.tags, "water"))
                && get(&w.tags, "natural") != Some("coastline")
            {
                continue;
            }
            let name = or(get(&w.tags, "name"), get(tags, "name"));
            let q = or(get(tags, "wikidata"), get(&w.tags, "wikidata"));
            let rid = if let Some(rel) = rel {
                q.as_deref()
                    .filter(|s| !s.is_empty())
                    .map(str::to_owned)
                    .or_else(|| Some(format!("R{}", rel.id)))
            } else {
                w.tags.get("wikidata").cloned()
            };
            let receiver = Receiver {
                object_type: "way",
                osm_id: w.id,
                name,
                kind: k,
                bank: if down {
                    if let Some(up) = upstream {
                        bank(mouth, up, w, &nodes)?
                    } else {
                        None
                    }
                } else {
                    None
                },
                wikidata_id: q,
                flow_direction: None,
                connection_kind: if down
                    && i == 0
                    && external.len() == 1
                    && external.contains(&w.id)
                {
                    Some("continuation")
                } else {
                    None
                },
                river_id: rid,
                metadata_relation_id: rel.map(|r| r.id),
            };
            candidates.push((!down, !truth(receiver.name.as_deref()), receiver));
        }
        candidates.sort_by_key(|(p, n, c)| (*p, *n, c.osm_id));
        if !candidates.is_empty() {
            Some(candidates.remove(0).2)
        } else {
            r.relations
                .iter()
                .find(|rel| {
                    (get(&rel.tags, "natural") == Some("water") || truth(get(&rel.tags, "water")))
                        && rel
                            .members
                            .iter()
                            .filter(|m| m.object_type.as_deref() == Some("way"))
                            .filter_map(|m| m.direct_reference)
                            .any(|id| ways.get(&id).is_some_and(|w| w.nodes.contains(&mouth)))
                })
                .map(|rel| Receiver {
                    object_type: "relation",
                    osm_id: rel.id,
                    name: rel.tags.get("name").cloned(),
                    kind: kind(&rel.tags),
                    bank: None,
                    wikidata_id: rel.tags.get("wikidata").cloned(),
                    flow_direction: None,
                    connection_kind: None,
                    river_id: None,
                    metadata_relation_id: Some(rel.id),
                })
        }
    };
    Ok(json!({"schema_version":1,"receiver":receiver}))
}
pub fn run() -> Result<Value, String> {
    let r = serde_json::from_reader(BufReader::new(io::stdin().lock()))
        .map_err(|e| format!("invalid endpoint connections request: {e}"))?;
    build(r)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn empty_last_or_value_is_preserved() {
        assert_eq!(or(Some(""), Some("")), Some("".into()));
        assert_eq!(or(Some("Q1"), Some("")), Some("Q1".into()));
    }
    #[test]
    fn pressure_is_only_a_main_connector() {
        let t = HashMap::from([("waterway".into(), "pressurised".into())]);
        assert!(flowing(&t, true));
        assert!(!flowing(&t, false));
    }
}
