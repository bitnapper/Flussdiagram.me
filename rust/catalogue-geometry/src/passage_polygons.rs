//! Native GEOS ring assembly, polygon overlay and segment endpoint projection.
use crate::geos::{Context, Geometry};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;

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
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Member {
    object_type: Option<String>,
    reference: Option<i64>,
    role: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Target {
    object_type: String,
    osm_id: i64,
    tags: HashMap<String, String>,
    node_ids: Vec<i64>,
    members: Vec<Member>,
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
    geos_library: String,
    geos_version: String,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    path: Vec<Position>,
    target: Target,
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
struct Segment {
    lower: f64,
    upper: f64,
    downstream: i64,
    upstream: i64,
}
fn coordinates(ids: &[i64], nodes: &HashMap<i64, Node>) -> Option<Vec<[f64; 2]>> {
    ids.iter()
        .map(|id| nodes.get(id).map(|n| [n.lon, n.lat]))
        .collect()
}
fn rings<'a>(
    context: &'a Context,
    ids: &[i64],
    ways: &HashMap<i64, Way>,
    nodes: &HashMap<i64, Node>,
) -> Result<Option<Geometry<'a>>, String> {
    let mut lines = Vec::new();
    for id in ids {
        let Some(way) = ways.get(id) else {
            return Ok(None);
        };
        if way.nodes.len() < 2 {
            return Ok(None);
        }
        let Some(coords) = coordinates(&way.nodes, nodes) else {
            return Ok(None);
        };
        lines.push(context.line(&coords)?);
    }
    Ok(Some(context.polygonize(&lines)?))
}
fn polygon<'a>(
    context: &'a Context,
    target: &Target,
    ways: &HashMap<i64, Way>,
    nodes: &HashMap<i64, Node>,
) -> Result<Option<Geometry<'a>>, String> {
    if target.object_type == "way" {
        if !target.members.is_empty() {
            return Err("Way polygon has relation members".into());
        }
        if target.node_ids.len() < 4 || target.node_ids.first() != target.node_ids.last() {
            return Ok(None);
        }
        let Some(coords) = coordinates(&target.node_ids, nodes) else {
            return Ok(None);
        };
        return Ok(Some(context.polygon(&coords)?));
    }
    if target.object_type != "relation" || !target.node_ids.is_empty() {
        return Err("invalid polygon target object type or nodes".into());
    }
    let (mut outer, mut inner) = (Vec::new(), Vec::new());
    for member in &target.members {
        if member.object_type.as_deref() != Some("way") {
            return Ok(None);
        }
        let role = member
            .role
            .as_deref()
            .filter(|r| !r.is_empty())
            .unwrap_or("outer");
        let group = match role {
            "outer" => &mut outer,
            "inner" => &mut inner,
            _ => continue,
        };
        group.push(
            member
                .reference
                .ok_or("polygon member is missing its reference")?,
        );
    }
    if outer.is_empty() {
        return Ok(None);
    }
    let Some(outer) = rings(context, &outer, ways, nodes)? else {
        return Ok(None);
    };
    let Some(inner) = rings(context, &inner, ways, nodes)? else {
        return Ok(None);
    };
    if outer.count()? == 0 {
        return Ok(None);
    }
    let outer = outer.union()?;
    let result = if inner.count()? > 0 {
        outer.difference(&inner.union()?)?
    } else {
        outer
    };
    if result.empty()? || !result.valid()? {
        return Ok(None);
    }
    Ok(Some(result))
}
fn covers_bounds(bounds: [f64; 4], n: &Node) -> bool {
    bounds[0] <= n.lon && n.lon <= bounds[2] && bounds[1] <= n.lat && n.lat <= bounds[3]
}
fn project(
    context: &Context,
    geometry: &Geometry<'_>,
    target: &Target,
    path: &[Position],
    nodes: &HashMap<i64, Node>,
) -> Result<Option<Passage>, String> {
    if geometry.empty()? || !geometry.valid()? {
        return Ok(None);
    }
    let bounds = geometry.bounds()?;
    let boundary = geometry.boundary()?;
    let mut segments: Vec<Segment> = Vec::new();
    for pair in path.windows(2) {
        let (downstream, upstream) = (&pair[0], &pair[1]);
        let (Some(a), Some(b)) = (nodes.get(&downstream.id), nodes.get(&upstream.id)) else {
            continue;
        };
        if a.lon.max(b.lon) < bounds[0]
            || a.lon.min(b.lon) > bounds[2]
            || a.lat.max(b.lat) < bounds[1]
            || a.lat.min(b.lat) > bounds[3]
        {
            continue;
        }
        let line = context.line(&[[a.lon, a.lat], [b.lon, b.lat]])?;
        let length = line.length()?;
        if length == 0. {
            continue;
        }
        let interior = line.intersection(geometry)?.difference(&boundary)?;
        for piece in interior.line_parts()? {
            if piece.length()? <= 0. {
                continue;
            }
            let mut values = [0.; 2];
            for (i, endpoint) in piece.endpoints()?.into_iter().enumerate() {
                let fraction = line.project(&context.point(endpoint)?)? / length;
                values[i] = (downstream.distance_m
                    + fraction * (upstream.distance_m - downstream.distance_m))
                    / 1000.;
                if !values[i].is_finite() {
                    return Err("non-finite polygon passage kilometre".into());
                }
            }
            if values[1] < values[0] {
                values.swap(0, 1);
            }
            segments.push(Segment {
                lower: values[0],
                upper: values[1],
                downstream: downstream.id,
                upstream: upstream.id,
            });
        }
    }
    if segments.is_empty() {
        return Ok(None);
    }
    let (mut first, mut last) = (&segments[0], &segments[0]);
    for segment in &segments[1..] {
        if segment.lower < first.lower {
            first = segment;
        }
        if segment.upper > last.upper {
            last = segment;
        }
    }
    let mut matched_node_ids = Vec::new();
    for position in path {
        let Some(node) = nodes.get(&position.id) else {
            continue;
        };
        if covers_bounds(bounds, node) && geometry.covers(&context.point([node.lon, node.lat])?)? {
            matched_node_ids.push(position.id);
        }
    }
    Ok(Some(Passage {
        object_type: target.object_type.clone(),
        osm_id: target.osm_id,
        kind: target
            .tags
            .get("water")
            .filter(|s| !s.is_empty())
            .map_or("water", String::as_str)
            .into(),
        label: target.tags.get("name").cloned(),
        downstream_node_id: first.downstream,
        upstream_node_id: last.upstream,
        downstream_km: first.lower,
        upstream_km: last.upper,
        match_method: "polygon_intersection".into(),
        matched_node_ids,
    }))
}
fn build(r: Request) -> Result<Value, String> {
    if r.schema_version != 18 || r.geos_library.is_empty() || r.geos_version.is_empty() {
        return Err("invalid polygon passage schema or GEOS runtime".into());
    }
    let mut nodes = HashMap::new();
    for node in r.nodes {
        if !node.lon.is_finite() || !node.lat.is_finite() || nodes.insert(node.id, node).is_some() {
            return Err("invalid or duplicate polygon node".into());
        }
    }
    let mut ways = HashMap::new();
    for way in r.ways {
        if ways.insert(way.id, way).is_some() {
            return Err("duplicate polygon way".into());
        }
    }
    let mut distances = HashMap::new();
    for p in &r.path {
        if !p.distance_m.is_finite() || distances.get(&p.id).is_some_and(|d| *d != p.distance_m) {
            return Err("invalid or inconsistent polygon path distance".into());
        }
        distances.insert(p.id, p.distance_m);
    }
    if !["way", "relation"].contains(&r.target.object_type.as_str()) {
        return Err("invalid polygon target object type".into());
    }
    let context = Context::new(&r.geos_library, &r.geos_version)?;
    let passage = if let Some(geometry) = polygon(&context, &r.target, &ways, &nodes)? {
        project(&context, &geometry, &r.target, &r.path, &nodes)?
    } else {
        None
    };
    Ok(json!({"schema_version": 1, "geos_version": r.geos_version, "passage": passage}))
}
pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request()
        .map_err(|error| format!("invalid polygon passage request: {error}"))?;
    build(request)
}

/// Retained composition needs only route coordinates and this polygon's members.
/// The standalone protocol continues to validate its complete input packet.
pub(crate) fn retained(
    data: &crate::pbf::Imported,
    path: &Value,
    target: Value,
    library: &str,
    version: &str,
) -> Result<Value, String> {
    use std::collections::BTreeSet;
    let path: Vec<Position> = serde_json::from_value(path.clone()).map_err(|e| e.to_string())?;
    let target: Target = serde_json::from_value(target).map_err(|e| e.to_string())?;
    let mut selected: BTreeSet<i64> = path
        .iter()
        .map(|p| p.id)
        .chain(target.node_ids.iter().copied())
        .collect();
    let mut ways = Vec::new();
    let members: BTreeSet<_> = target
        .members
        .iter()
        .filter(|m| m.object_type.as_deref() == Some("way"))
        .filter_map(|m| m.reference)
        .collect();
    for id in members {
        if let Some(w) = data.ways.get(&id) {
            selected.extend(w.nodes.iter().copied());
            ways.push(Way {
                id,
                nodes: w.nodes.clone(),
            });
        }
    }
    let nodes = selected
        .into_iter()
        .filter_map(|id| {
            data.nodes.get(&id).map(|n| Node {
                id,
                lon: n.lon,
                lat: n.lat,
            })
        })
        .collect();
    build(Request {
        schema_version: 18,
        geos_library: library.into(),
        geos_version: version.into(),
        nodes,
        ways,
        path,
        target,
    })
}
