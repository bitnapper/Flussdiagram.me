//! Topological and point-containment passage plans; polygon overlay is separate.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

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
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Relation {
    id: i64,
    tags: HashMap<String, String>,
    outer_way_ids: Vec<i64>,
    inner_way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Position {
    id: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    path: Vec<Position>,
    relation_ids: Vec<i64>,
    way_ids: Vec<i64>,
    member_way_ids: Vec<i64>,
}
#[derive(Serialize)]
struct Passage {
    object_type: String,
    osm_id: i64,
    kind: String,
    label: Option<String>,
    downstream_node_id: i64,
    upstream_node_id: i64,
    downstream_km: f64,
    upstream_km: f64,
    match_method: String,
    matched_node_ids: Vec<i64>,
}
#[derive(Serialize)]
struct Plan {
    object_type: String,
    osm_id: i64,
    passage: Option<Passage>,
    needs_polygon: bool,
}
struct Ring<'a> {
    way: &'a Way,
    bounds: [f64; 4],
}
fn is_water_area(tags: &HashMap<String, String>) -> bool {
    (tags.get("natural").is_some_and(|s| s == "water")
        || tags.get("water").is_some_and(|s| !s.is_empty()))
        && tags.get("waterway").is_none_or(|value| value != "fairway")
        && !crate::raw::marine(
            tags.get("natural").map_or("", String::as_str),
            tags.get("water").map_or("", String::as_str),
        )
        && !crate::raw::flowing_area(
            tags.get("water").map_or("", String::as_str),
            tags.get("waterway").map_or("", String::as_str),
        )
}
fn rings<'a>(ways: &[&'a Way], nodes: &HashMap<i64, Node>) -> Vec<Ring<'a>> {
    ways.iter()
        .filter_map(|&way| {
            if way.nodes.len() < 4
                || way.nodes.first() != way.nodes.last()
                || way.nodes.iter().any(|id| !nodes.contains_key(id))
            {
                return None;
            }
            let first = &nodes[&way.nodes[0]];
            let mut bounds = [first.lon, first.lat, first.lon, first.lat];
            for id in &way.nodes {
                let n = &nodes[id];
                bounds[0] = bounds[0].min(n.lon);
                bounds[1] = bounds[1].min(n.lat);
                bounds[2] = bounds[2].max(n.lon);
                bounds[3] = bounds[3].max(n.lat);
            }
            Some(Ring { way, bounds })
        })
        .collect()
}
fn contains(ring: &Ring<'_>, point: &Node, nodes: &HashMap<i64, Node>) -> Result<bool, String> {
    let [west, south, east, north] = ring.bounds;
    if point.lon < west || point.lon > east || point.lat < south || point.lat > north {
        return Ok(false);
    }
    let mut inside = false;
    for pair in ring.way.nodes.windows(2) {
        let (a, b) = (&nodes[&pair[0]], &nodes[&pair[1]]);
        if (a.lat > point.lat) == (b.lat > point.lat) {
            continue;
        }
        let lon = (b.lon - a.lon) * (point.lat - a.lat) / (b.lat - a.lat) + a.lon;
        if !lon.is_finite() {
            return Err("non-finite passage containment coordinate".into());
        }
        if point.lon < lon {
            inside = !inside;
        }
    }
    Ok(inside)
}
fn any_contains(
    rings: &[Ring<'_>],
    point: &Node,
    nodes: &HashMap<i64, Node>,
) -> Result<bool, String> {
    for ring in rings {
        if contains(ring, point, nodes)? {
            return Ok(true);
        }
    }
    Ok(false)
}
fn water_hits(
    outer: &[&Way],
    inner: &[&Way],
    path: &[Position],
    nodes: &HashMap<i64, Node>,
    index: &HashMap<i64, usize>,
) -> Result<(Vec<i64>, bool), String> {
    let boundary: HashSet<_> = outer
        .iter()
        .chain(inner)
        .flat_map(|w| &w.nodes)
        .copied()
        .filter(|id| index.contains_key(id))
        .collect();
    let (outer, inner) = (rings(outer, nodes), rings(inner, nodes));
    let mut hits = boundary.clone();
    let mut used_containment = false;
    for position in path {
        let Some(point) = nodes.get(&position.id) else {
            continue;
        };
        if any_contains(&outer, point, nodes)? && !any_contains(&inner, point, nodes)? {
            used_containment |= !boundary.contains(&point.id);
            hits.insert(point.id);
        }
    }
    let mut hits: Vec<_> = hits.into_iter().collect();
    hits.sort_by_key(|id| index[id]);
    Ok((hits, used_containment))
}
fn from_hits(
    object_type: &str,
    osm_id: i64,
    tags: &HashMap<String, String>,
    mut hits: Vec<i64>,
    distances: &HashMap<i64, f64>,
    rapids: bool,
    containment: bool,
) -> Option<Passage> {
    if hits.len() < 2 {
        return None;
    }
    hits.sort_by(|a, b| distances[a].partial_cmp(&distances[b]).unwrap());
    let (downstream_node_id, upstream_node_id) = (hits[0], *hits.last().unwrap());
    let downstream_km = distances[&downstream_node_id] / 1000.;
    let upstream_km = distances[&upstream_node_id] / 1000.;
    if upstream_km <= downstream_km {
        return None;
    }
    Some(Passage {
        object_type: object_type.into(),
        osm_id,
        kind: if rapids {
            "rapids"
        } else {
            tags.get("water")
                .filter(|s| !s.is_empty())
                .map_or("water", String::as_str)
        }
        .into(),
        label: tags.get("name").cloned(),
        downstream_node_id,
        upstream_node_id,
        downstream_km,
        upstream_km,
        match_method: if containment {
            "contained_main_nodes"
        } else {
            "shared_main_nodes"
        }
        .into(),
        matched_node_ids: hits,
    })
}
fn selected<'a, T>(ids: &[i64], objects: &'a HashMap<i64, T>) -> Result<Vec<&'a T>, String> {
    let mut seen = HashSet::new();
    ids.iter()
        .map(|id| {
            if !seen.insert(id) {
                return Err("duplicate passage candidate ID".into());
            }
            objects
                .get(id)
                .ok_or_else(|| "unknown passage candidate ID".into())
        })
        .collect()
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 17 {
        return Err("unsupported passage nodes schema_version".into());
    }
    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid or duplicate passage node".into());
        }
    }
    let mut ways = HashMap::new();
    for way in r.ways {
        if ways.insert(way.id, way).is_some() {
            return Err("duplicate passage way".into());
        }
    }
    let mut relations = HashMap::new();
    for relation in r.relations {
        if relations.insert(relation.id, relation).is_some() {
            return Err("duplicate passage relation".into());
        }
    }
    let mut index = HashMap::new();
    let mut distances = HashMap::new();
    for (i, p) in r.path.iter().enumerate() {
        if !p.distance_m.is_finite() || distances.get(&p.id).is_some_and(|old| *old != p.distance_m)
        {
            return Err("invalid or inconsistent passage path position".into());
        }
        index.insert(p.id, i);
        distances.insert(p.id, p.distance_m);
    }
    let selected_relations = selected(&r.relation_ids, &relations)?;
    let selected_ways = selected(&r.way_ids, &ways)?;
    let mut members: HashSet<_> = r.member_way_ids.into_iter().collect();
    let mut plans = Vec::new();
    for rel in selected_relations {
        if !rel.tags.get("type").is_some_and(|s| s == "multipolygon") || !is_water_area(&rel.tags) {
            continue;
        }
        let outer: Vec<_> = rel
            .outer_way_ids
            .iter()
            .filter_map(|id| ways.get(id))
            .collect();
        let inner: Vec<_> = rel
            .inner_way_ids
            .iter()
            .filter_map(|id| ways.get(id))
            .collect();
        let (hits, containment) = water_hits(&outer, &inner, &r.path, &nodes, &index)?;
        let passage = from_hits(
            "relation",
            rel.id,
            &rel.tags,
            hits,
            &distances,
            false,
            containment,
        );
        members.extend(rel.outer_way_ids.iter().chain(&rel.inner_way_ids).copied());
        plans.push(Plan {
            object_type: "relation".into(),
            osm_id: rel.id,
            needs_polygon: passage.is_none(),
            passage,
        });
    }
    for way in selected_ways {
        let rapids = way.tags.get("waterway").is_some_and(|s| s == "rapids");
        let area = !members.contains(&way.id)
            && way.nodes.len() >= 4
            && way.nodes.first() == way.nodes.last()
            && is_water_area(&way.tags);
        if !rapids && !area {
            continue;
        }
        let (hits, containment) = if area {
            water_hits(&[way], &[], &r.path, &nodes, &index)?
        } else {
            let mut ids: Vec<_> = way
                .nodes
                .iter()
                .copied()
                .filter(|id| index.contains_key(id))
                .collect::<HashSet<_>>()
                .into_iter()
                .collect();
            ids.sort_by_key(|id| index[id]);
            (ids, false)
        };
        let passage = from_hits(
            "way",
            way.id,
            &way.tags,
            hits,
            &distances,
            rapids,
            containment,
        );
        let needs_polygon =
            passage.is_none() && area && way.nodes.iter().all(|id| nodes.contains_key(id));
        plans.push(Plan {
            object_type: "way".into(),
            osm_id: way.id,
            passage,
            needs_polygon,
        });
    }
    Ok(json!({"schema_version": 1, "plans": plans}))
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request()
        .map_err(|error| format!("invalid passage nodes request: {error}"))?;
    build(request)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inner_boundary_nodes_remain_topological_hits() {
        let r: Request = serde_json::from_value(json!({
            "schema_version":17,
            "nodes":[],
            "ways":[{"id":10,"nodes":[1,2],"tags":{}},
                    {"id":11,"nodes":[3,4],"tags":{}}],
            "relations":[{"id":20,"tags":{"type":"multipolygon","natural":"water"},
                          "outer_way_ids":[10],"inner_way_ids":[11]}],
            "path":[{"id":1,"distance_m":0.0},{"id":3,"distance_m":1000.0}],
            "relation_ids":[20],"way_ids":[10,11],"member_way_ids":[]
        }))
        .unwrap();
        let output = build(r).unwrap();
        assert_eq!(output["plans"].as_array().unwrap().len(), 1);
        assert_eq!(
            output["plans"][0]["passage"]["matched_node_ids"],
            json!([1, 3])
        );
    }

    #[test]
    fn source_order_resolves_equal_distance_hit_ties() {
        let tags = HashMap::new();
        let distances = HashMap::from([(1, 0.), (2, 0.), (3, 1000.), (4, 1000.)]);
        let passage =
            from_hits("way", 9, &tags, vec![2, 1, 4, 3], &distances, false, false).unwrap();
        assert_eq!(passage.downstream_node_id, 2);
        assert_eq!(passage.upstream_node_id, 3);
        assert_eq!(passage.matched_node_ids, vec![2, 1, 4, 3]);
    }
}
