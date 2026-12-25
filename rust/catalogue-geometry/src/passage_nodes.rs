//! Topological and point-containment passage plans; polygon overlay is separate.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Clone, Copy, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Node {
    pub(crate) id: i64,
    pub(crate) lon: f64,
    pub(crate) lat: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Way {
    pub(crate) id: i64,
    pub(crate) nodes: Vec<i64>,
    pub(crate) tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Relation {
    pub(crate) id: i64,
    pub(crate) tags: HashMap<String, String>,
    pub(crate) outer_way_ids: Vec<i64>,
    pub(crate) inner_way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Position {
    pub(crate) id: i64,
    pub(crate) distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    pub(crate) schema_version: u32,
    pub(crate) nodes: Vec<Node>,
    pub(crate) ways: Vec<Way>,
    pub(crate) relations: Vec<Relation>,
    pub(crate) path: Vec<Position>,
    pub(crate) relation_ids: Vec<i64>,
    pub(crate) way_ids: Vec<i64>,
    pub(crate) member_way_ids: Vec<i64>,
}
#[derive(Serialize)]
pub(crate) struct Passage {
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
pub(crate) struct Plan {
    pub(crate) object_type: String,
    pub(crate) osm_id: i64,
    pub(crate) passage: Option<Passage>,
    pub(crate) needs_polygon: bool,
}
struct Ring {
    points: Vec<Node>,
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
// Materialize just the polygon being checked. The path is reused for
// all polygons, while each ring's coordinates are dropped after water_hits.
fn rings(ways: &[&Way], node: &impl Fn(&i64) -> Option<Node>) -> Vec<Ring> {
    ways.iter()
        .filter_map(|way| {
            if way.nodes.len() < 4 || way.nodes.first() != way.nodes.last() {
                return None;
            }
            let points = way.nodes.iter().map(node).collect::<Option<Vec<_>>>()?;
            let first = points[0];
            let mut bounds = [first.lon, first.lat, first.lon, first.lat];
            for n in &points {
                bounds[0] = bounds[0].min(n.lon);
                bounds[1] = bounds[1].min(n.lat);
                bounds[2] = bounds[2].max(n.lon);
                bounds[3] = bounds[3].max(n.lat);
            }
            Some(Ring { points, bounds })
        })
        .collect()
}
fn contains(ring: &Ring, point: &Node) -> Result<bool, String> {
    let [west, south, east, north] = ring.bounds;
    if point.lon < west || point.lon > east || point.lat < south || point.lat > north {
        return Ok(false);
    }
    let mut inside = false;
    for pair in ring.points.windows(2) {
        let (a, b) = (&pair[0], &pair[1]);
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
fn any_contains(rings: &[Ring], point: &Node) -> Result<bool, String> {
    for ring in rings {
        if contains(ring, point)? {
            return Ok(true);
        }
    }
    Ok(false)
}
fn water_hits(
    outer: &[&Way],
    inner: &[&Way],
    path: &[Node],
    node: &impl Fn(&i64) -> Option<Node>,
    index: &HashMap<i64, usize>,
) -> Result<(Vec<i64>, bool), String> {
    let boundary: HashSet<_> = outer
        .iter()
        .chain(inner)
        .flat_map(|w| &w.nodes)
        .copied()
        .filter(|id| index.contains_key(id))
        .collect();
    let (outer, inner) = (rings(outer, node), rings(inner, node));
    let mut hits = boundary.clone();
    let mut used_containment = false;
    for point in path {
        if any_contains(&outer, point)? && !any_contains(&inner, point)? {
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
    Ok(json!({"schema_version": 1, "plans": build_with_nodes(r, None)?}))
}

pub(crate) fn retained(r: Request, nodes: &crate::node_store::Nodes) -> Result<Vec<Plan>, String> {
    build_with_nodes(r, Some(nodes))
}

fn build_with_nodes(
    r: Request,
    retained: Option<&crate::node_store::Nodes>,
) -> Result<Vec<Plan>, String> {
    if r.schema_version != 17 {
        return Err("unsupported passage nodes schema_version".into());
    }
    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid or duplicate passage node".into());
        }
    }
    let node = |id: &i64| match retained {
        Some(data) => data.get(id).map(|p| Node {
            id: *id,
            lon: p.lon,
            lat: p.lat,
        }),
        None => nodes.get(id).copied(),
    };
    if retained.is_some()
        && r.path
            .iter()
            .map(|p| &p.id)
            .chain(r.ways.iter().flat_map(|w| &w.nodes))
            .filter_map(node)
            .any(|p| !p.lon.is_finite() || !p.lat.is_finite())
    {
        return Err("invalid or duplicate passage node".into());
    }
    let path: Vec<_> = r.path.iter().filter_map(|p| node(&p.id)).collect();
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
        let (hits, containment) = water_hits(&outer, &inner, &path, &node, &index)?;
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
            water_hits(&[way], &[], &path, &node, &index)?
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
            passage.is_none() && area && way.nodes.iter().all(|id| node(id).is_some());
        plans.push(Plan {
            object_type: "way".into(),
            osm_id: way.id,
            passage,
            needs_polygon,
        });
    }
    Ok(plans)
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
    fn retained_coordinates_match_supplied_rings_and_missing_nodes() {
        let request = json!({
            "schema_version":17, "nodes":[],
            "ways":[{"id":10,"nodes":[1,2,3,4,1],"tags":{"natural":"water"}}],
            "relations":[], "relation_ids":[], "way_ids":[10], "member_way_ids":[],
            "path":[{"id":5,"distance_m":0.0},{"id":6,"distance_m":1000.0}]
        });
        let mut points = vec![
            (1, 0., 0.),
            (2, 2., 0.),
            (3, 2., 2.),
            (4, 0., 2.),
            (5, 0.5, 0.5),
            (6, 1.5, 1.5),
        ];
        for complete in [true, false] {
            let nodes = points
                .iter()
                .map(|&(id, lon, lat)| (id, crate::Node { id, lon, lat }))
                .collect();
            let result =
                retained(serde_json::from_value(request.clone()).unwrap(), &nodes).unwrap();
            let result = json!({"schema_version": 1, "plans":result});
            let mut supplied = request.clone();
            supplied["nodes"] = Value::Array(
                points
                    .iter()
                    .map(|&(id, lon, lat)| json!({"id":id,"lon":lon,"lat":lat}))
                    .collect(),
            );
            assert_eq!(
                result,
                build(serde_json::from_value(supplied).unwrap()).unwrap()
            );
            assert_eq!(!result["plans"][0]["passage"].is_null(), complete);
            points.retain(|p| p.0 != 3);
        }
    }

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
