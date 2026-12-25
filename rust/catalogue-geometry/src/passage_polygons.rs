//! Native GEOS ring assembly, polygon overlay and segment endpoint projection.
use crate::geos::{Context, Geometry};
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
/// Sorted envelope indexes retain original path ordinals, including repeated nodes.
struct RouteIndex {
    segments: Vec<(f64, [f64; 4], usize)>,
    nodes: Vec<(f64, usize)>,
}
impl RouteIndex {
    fn new(path: &[Position], nodes: &HashMap<i64, Node>) -> Self {
        let mut segments = Vec::new();
        for (i, pair) in path.windows(2).enumerate() {
            if let (Some(a), Some(b)) = (nodes.get(&pair[0].id), nodes.get(&pair[1].id)) {
                let bounds = [
                    a.lon.min(b.lon),
                    a.lat.min(b.lat),
                    a.lon.max(b.lon),
                    a.lat.max(b.lat),
                ];
                segments.push((bounds[0], bounds, i));
            }
        }
        segments.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut points: Vec<_> = path
            .iter()
            .enumerate()
            .filter_map(|(i, p)| nodes.get(&p.id).map(|n| (n.lon, i)))
            .collect();
        points.sort_by(|a, b| a.0.total_cmp(&b.0));
        Self {
            segments,
            nodes: points,
        }
    }
    fn segments(&self, bounds: [f64; 4]) -> Vec<usize> {
        let end = self.segments.partition_point(|s| s.0 <= bounds[2]);
        let mut result: Vec<_> = self.segments[..end]
            .iter()
            .filter(|(_, b, _)| b[2] >= bounds[0] && b[1] <= bounds[3] && b[3] >= bounds[1])
            .map(|s| s.2)
            .collect();
        result.sort_unstable();
        result
    }
    fn nodes(&self, bounds: [f64; 4]) -> Vec<usize> {
        let start = self.nodes.partition_point(|n| n.0 < bounds[0]);
        let end = self.nodes.partition_point(|n| n.0 <= bounds[2]);
        let mut result: Vec<_> = self.nodes[start..end].iter().map(|n| n.1).collect();
        result.sort_unstable();
        result
    }
}
fn project(
    context: &Context,
    geometry: &Geometry<'_>,
    target: &Target,
    path: &[Position],
    nodes: &HashMap<i64, Node>,
    index: &RouteIndex,
) -> Result<Option<Passage>, String> {
    if geometry.empty()? || !geometry.valid()? {
        return Ok(None);
    }
    let bounds = geometry.bounds()?;
    let boundary = geometry.boundary()?;
    let mut segments: Vec<Segment> = Vec::new();
    for ordinal in index.segments(bounds) {
        let pair = &path[ordinal..ordinal + 2];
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
    for ordinal in index.nodes(bounds) {
        let position = &path[ordinal];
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
        project(
            &context,
            &geometry,
            &r.target,
            &r.path,
            &nodes,
            &RouteIndex::new(&r.path, &nodes),
        )?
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

/// Shared route state for all polygon checks on one retained path.
/// The standalone protocol continues to validate its complete input packet.
pub(crate) struct RetainedRoute {
    path: Vec<Position>,
    nodes: HashMap<i64, Node>,
    index: RouteIndex,
    context: Context,
    version: String,
}
impl RetainedRoute {
    pub(crate) fn new(
        data: &crate::pbf::Imported,
        path: &[Value],
        library: &str,
        version: &str,
    ) -> Result<Self, String> {
        let path: Vec<Position> = path
            .iter()
            .map(|p| serde_json::from_value(p.clone()).map_err(|e| e.to_string()))
            .collect::<Result<_, _>>()?;
        let mut distances = HashMap::new();
        let mut nodes = HashMap::new();
        for p in &path {
            if !p.distance_m.is_finite() || distances.get(&p.id).is_some_and(|d| *d != p.distance_m)
            {
                return Err("invalid or inconsistent polygon path distance".into());
            }
            distances.insert(p.id, p.distance_m);
            if let Some(n) = data.nodes.get(&p.id) {
                nodes.insert(
                    p.id,
                    Node {
                        id: p.id,
                        lon: n.lon,
                        lat: n.lat,
                    },
                );
            }
        }
        let index = RouteIndex::new(&path, &nodes);
        Ok(Self {
            path,
            nodes,
            index,
            context: Context::new(library, version)?,
            version: version.into(),
        })
    }
    pub(crate) fn passage(
        &self,
        data: &crate::pbf::Imported,
        target: Value,
    ) -> Result<Value, String> {
        let target: Target = serde_json::from_value(target).map_err(|e| e.to_string())?;
        let mut ways = HashMap::new();
        let mut nodes = HashMap::new();
        let mut add_node = |id: &i64| {
            if let Some(n) = data.nodes.get(id) {
                nodes.insert(
                    *id,
                    Node {
                        id: *id,
                        lon: n.lon,
                        lat: n.lat,
                    },
                );
            }
        };
        for id in &target.node_ids {
            add_node(id);
        }
        for member in &target.members {
            if member.object_type.as_deref() != Some("way") {
                continue;
            }
            if let Some(w) = member.reference.and_then(|id| data.ways.get(&id)) {
                for id in &w.nodes {
                    add_node(id);
                }
                ways.insert(
                    w.id,
                    Way {
                        id: w.id,
                        nodes: w.nodes.to_vec(),
                    },
                );
            }
        }
        let passage = if let Some(geometry) = polygon(&self.context, &target, &ways, &nodes)? {
            project(
                &self.context,
                &geometry,
                &target,
                &self.path,
                &self.nodes,
                &self.index,
            )?
        } else {
            None
        };
        Ok(json!({"schema_version":1, "geos_version":self.version, "passage":passage}))
    }
}

pub(crate) fn route_leaves_water(
    context: &Context,
    target: Value,
    route: &[i64],
    way_nodes: impl Fn(i64) -> Option<Vec<i64>>,
    coords: impl Fn(i64) -> Option<[f64; 2]>,
) -> Result<Option<bool>, String> {
    let target: Target = serde_json::from_value(target).map_err(|e| e.to_string())?;
    let mut ways = HashMap::new();
    let mut ends = [HashSet::new(), HashSet::new()];
    for member in &target.members {
        if member.object_type.as_deref() != Some("way") {
            return Ok(None);
        }
        let group = match member.role.as_deref() {
            None | Some("" | "outer") => 0,
            Some("inner") => 1,
            _ => continue,
        };
        let Some(id) = member.reference else {
            return Ok(None);
        };
        let Some(nodes) = way_nodes(id).filter(|nodes| nodes.len() >= 2) else {
            return Ok(None);
        };
        for end in [nodes[0], nodes[nodes.len() - 1]] {
            if !ends[group].insert(end) {
                ends[group].remove(&end);
            }
        }
        ways.insert(id, Way { id, nodes });
    }
    if ends.iter().any(|group| !group.is_empty()) {
        return Ok(None);
    }
    let mut nodes = HashMap::new();
    for &id in target
        .node_ids
        .iter()
        .chain(ways.values().flat_map(|way| &way.nodes))
        .chain(route)
    {
        let Some([lon, lat]) = coords(id).filter(|p| p.iter().all(|v| v.is_finite())) else {
            return Ok(None);
        };
        nodes.insert(id, Node { id, lon, lat });
    }
    let Some(area) = polygon(context, &target, &ways, &nodes)? else {
        return Ok(None);
    };
    if area.empty()? || !area.valid()? {
        return Ok(None);
    }
    let line = context.line(&coordinates(route, &nodes).ok_or("missing QA route coordinates")?)?;
    Ok(Some(line.difference(&area)?.length()? > 0.))
}
