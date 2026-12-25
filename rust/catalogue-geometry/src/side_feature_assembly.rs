//! Physical side-route distances, feature association and stable assembly.
use crate::{main_path, path_events, transfer_donor};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Node {
    id: i64,
    lon: f64,
    lat: f64,
    tags: HashMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    tags: HashMap<String, String>,
}
use crate::way_metadata::Relation;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edge {
    a: i64,
    b: i64,
    length_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Port {
    node_id: Value,
    role: Option<String>,
    km: f64,
}
#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
struct Route {
    node_ids: Vec<i64>,
    start_distance_km: f64,
    end_distance_km: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Parent {
    kind: String,
    way_ids: Vec<i64>,
    relation_id: Option<i64>,
    path: Vec<i64>,
    side_paths: Vec<Route>,
    connections: Vec<Port>,
    existing_event_kms: Vec<f64>,
    existing_child_kms: Vec<f64>,
}
#[derive(Deserialize, Serialize, Clone, Hash, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Identity {
    object_type: String,
    osm_id: Option<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Prepare {
    schema_version: u32,
    mode: String,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    memberships: HashMap<i64, Vec<i64>>,
    edges: Vec<Edge>,
    main_nodes: Vec<i64>,
    main_way_ids: Vec<i64>,
    parents: Vec<Parent>,
    side_node_orders: Vec<Vec<i64>>,
    event_owners: Vec<usize>,
    child_owners: Vec<usize>,
    assigned_events: Vec<Identity>,
    feature_specs: Vec<path_events::Spec>,
    sum_mode: main_path::SumMode,
}
#[derive(Serialize, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
struct Distance {
    node: i64,
    distance_m: f64,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct RouteFrame {
    node_ids: Vec<i64>,
    total_m: f64,
    from_mouth: Vec<Distance>,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Frame {
    parent_index: usize,
    event_owner: usize,
    child_owner: usize,
    side_nodes: Vec<i64>,
    distances: Vec<Distance>,
    total_m: f64,
    outlet_km: f64,
    inlet_km: f64,
    side_paths: Vec<Route>,
    routes: Vec<RouteFrame>,
    point_events: Vec<Value>,
    children: Vec<Value>,
    existing_event_kms: Vec<f64>,
    existing_child_kms: Vec<f64>,
}
fn key(a: i64, b: i64) -> (i64, i64) {
    if a < b {
        (a, b)
    } else {
        (b, a)
    }
}
fn tag<'a>(t: &'a HashMap<String, String>, k: &str) -> &'a str {
    t.get(k).map_or("", String::as_str)
}
fn route_index(routes: &[Route], node: i64) -> Option<usize> {
    routes
        .iter()
        .position(|r| r.node_ids.len() > 2 && r.node_ids[1..r.node_ids.len() - 1].contains(&node))
}
fn project(side_km: f64, total: f64, outlet: f64, inlet: f64) -> f64 {
    outlet + side_km * 1000. / total * (inlet - outlet)
}
fn put(
    distances: &mut Vec<Distance>,
    positions: &mut HashMap<i64, usize>,
    node: i64,
    value: f64,
    overwrite: bool,
) {
    if let Some(i) = positions.get(&node) {
        if overwrite {
            distances[*i].distance_m = value;
        }
    } else {
        positions.insert(node, distances.len());
        distances.push(Distance {
            node,
            distance_m: value,
        });
    }
}
fn walk(path: &[i64], edges: &HashMap<(i64, i64), f64>) -> Result<Vec<Distance>, String> {
    let mut distances = vec![];
    let mut pos = HashMap::new();
    let first = *path.first().ok_or("empty side route")?;
    put(&mut distances, &mut pos, first, 0., true);
    for p in path.windows(2) {
        let value = distances[pos[&p[0]]].distance_m
            + edges
                .get(&key(p[0], p[1]))
                .ok_or("missing side route edge")?;
        put(&mut distances, &mut pos, p[1], value, true);
    }
    Ok(distances)
}
fn point(
    node: Option<i64>,
    km: f64,
    kind: &str,
    label: &str,
    object_type: &str,
    osm_id: Option<i64>,
) -> Value {
    json!({"node_id":node,"km":km,"kind":kind,"label":label,"object_type":object_type,"osm_id":osm_id,
        "match_method":null,"matched_node_ids":[],"matched_km_range":[],"boundary_object_type":null,
        "boundary_osm_id":null,"side_distance_km":null,"side_route_index":null})
}
fn prepare(r: Prepare) -> Result<Value, String> {
    if r.schema_version != 41
        || r.mode != "prepare"
        || r.parents.len() != r.side_node_orders.len()
        || r.parents.len() != r.event_owners.len()
        || r.parents.len() != r.child_owners.len()
        || r.event_owners
            .iter()
            .enumerate()
            .any(|(i, o)| *o > i || r.event_owners[*o] != *o)
        || r.child_owners
            .iter()
            .enumerate()
            .any(|(i, o)| *o > i || r.child_owners[*o] != *o)
    {
        return Err("invalid side assembly preparation".into());
    }
    path_events::validate_specs(&r.feature_specs)?;
    let mut nodes = HashMap::new();
    for n in r.nodes {
        if !n.lon.is_finite() || !n.lat.is_finite() || nodes.insert(n.id, n).is_some() {
            return Err("invalid side assembly node".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate side relation".into());
        }
    }
    if r.memberships
        .values()
        .flatten()
        .any(|id| !relations.contains_key(id))
    {
        return Err("unknown side relation membership".into());
    }
    let mut way_ids = HashSet::new();
    if r.ways.iter().any(|w| !way_ids.insert(w.id)) {
        return Err("duplicate side assembly way".into());
    }
    let mut edges = HashMap::new();
    for e in r.edges {
        if e.a == e.b
            || !e.length_m.is_finite()
            || e.length_m < 0.
            || edges.insert(key(e.a, e.b), e.length_m).is_some()
        {
            return Err("invalid side assembly edge".into());
        }
    }
    let main_nodes: HashSet<_> = r.main_nodes.into_iter().collect();
    let main_ways: HashSet<_> = r.main_way_ids.into_iter().collect();
    let side_ways: HashSet<_> = r
        .parents
        .iter()
        .filter(|p| p.kind == "side_stream")
        .flat_map(|p| p.way_ids.iter().copied())
        .collect();
    let mut assigned_ways = HashSet::new();
    let mut assigned_nodes: HashSet<_> = r
        .assigned_events
        .iter()
        .filter(|e| e.object_type == "node")
        .filter_map(|e| e.osm_id)
        .collect();
    let mut frames = vec![];
    for (parent_index, (parent, order)) in r.parents.into_iter().zip(r.side_node_orders).enumerate()
    {
        if parent.kind != "side_stream" || parent.path.len() < 3 {
            continue;
        }
        let mut side_nodes: HashSet<_> = parent.path[1..parent.path.len() - 1]
            .iter()
            .copied()
            .collect();
        for route in &parent.side_paths {
            if route.node_ids.len() > 2 {
                side_nodes.extend(&route.node_ids[1..route.node_ids.len() - 1]);
            }
        }
        if order.iter().copied().collect::<HashSet<_>>() != side_nodes
            || order.len() != side_nodes.len()
        {
            return Err("invalid side node iteration contract".into());
        }
        if side_nodes.is_empty() {
            continue;
        }
        let mut distances = walk(&parent.path, &edges)?;
        let mut positions: HashMap<_, _> = distances
            .iter()
            .enumerate()
            .map(|(i, d)| (d.node, i))
            .collect();
        let total = distances[positions[parent.path.last().unwrap()]].distance_m;
        for route in &parent.side_paths {
            if !route.start_distance_km.is_finite() || !route.end_distance_km.is_finite() {
                return Err("invalid alternate side station".into());
            }
            let lengths: Vec<_> = route
                .node_ids
                .windows(2)
                .map(|p| {
                    edges
                        .get(&key(p[0], p[1]))
                        .copied()
                        .ok_or("missing alternate side edge")
                })
                .collect::<Result<_, _>>()?;
            let length = main_path::sum(lengths.iter().copied(), &r.sum_mode);
            if length == 0. {
                continue;
            }
            let start = route.start_distance_km * 1000.;
            let span = (route.end_distance_km - route.start_distance_km) * 1000.;
            let mut walked = 0.;
            for (p, len) in route.node_ids.windows(2).zip(lengths) {
                walked += len;
                put(
                    &mut distances,
                    &mut positions,
                    p[1],
                    start + span * walked / length,
                    false,
                );
            }
        }
        let mut outlet = None;
        let mut inlet = None;
        for port in &parent.connections {
            if !port.km.is_finite() {
                return Err("invalid side port station".into());
            }
            if ![parent.path[0], *parent.path.last().unwrap()]
                .iter()
                .any(|n| transfer_donor::node_matches(Some(&port.node_id), *n))
            {
                continue;
            }
            match port.role.as_deref() {
                Some("outlet") => outlet = Some(port.km),
                Some("inlet") => inlet = Some(port.km),
                _ => {}
            }
        }
        let (Some(outlet), Some(inlet)) = (outlet, inlet) else {
            continue;
        };
        if total == 0. {
            continue;
        }
        let mut routes = vec![];
        for path in
            std::iter::once(&parent.path).chain(parent.side_paths.iter().map(|r| &r.node_ids))
        {
            let route_distances = walk(path, &edges)?;
            let route_total = route_distances
                .iter()
                .find(|d| d.node == *path.last().unwrap())
                .unwrap()
                .distance_m;
            routes.push(RouteFrame {
                node_ids: path.clone(),
                total_m: route_total,
                from_mouth: route_distances
                    .into_iter()
                    .map(|d| Distance {
                        node: d.node,
                        distance_m: route_total - d.distance_m,
                    })
                    .collect(),
            });
        }
        let mut point_events = vec![];
        for id in &order {
            if assigned_nodes.contains(id) {
                continue;
            }
            let n = nodes.get(id).ok_or("missing side feature node")?;
            if let Some(kind) = r.feature_specs.iter().find_map(|s| s.classify(&n.tags)) {
                let side_km = distances[*positions.get(id).ok_or("missing side node distance")?]
                    .distance_m
                    / 1000.;
                let mut event = point(
                    Some(*id),
                    project(side_km, total, outlet, inlet),
                    kind,
                    tag(&n.tags, "name"),
                    "node",
                    Some(*id),
                );
                event["side_distance_km"] = json!(side_km);
                event["side_route_index"] = json!(route_index(&parent.side_paths, *id));
                point_events.push(event);
                assigned_nodes.insert(*id);
            }
        }
        let mut children = vec![];
        for w in &r.ways {
            if main_ways.contains(&w.id)
                || side_ways.contains(&w.id)
                || assigned_ways.contains(&w.id)
                || !crate::shared_data::flowing_kind(tag(&w.tags, "waterway"), false)
                || w.nodes.iter().any(|n| main_nodes.contains(n))
            {
                continue;
            }
            let hits: HashSet<_> = w
                .nodes
                .iter()
                .filter(|n| side_nodes.contains(n))
                .copied()
                .collect();
            if hits.len() != 1 || w.nodes.last().is_none_or(|n| !hits.contains(n)) {
                continue;
            }
            let junction = *w.nodes.last().unwrap();
            let n = nodes.get(&junction).ok_or("missing side tributary node")?;
            let rel = crate::way_metadata::for_way(w.id, &w.tags, &r.memberships, &relations)
                .filter(|rel| Some(rel.id) != parent.relation_id);
            let label = w
                .tags
                .get("name")
                .filter(|s| !s.is_empty())
                .cloned()
                .or_else(|| rel.and_then(|r| r.tags.get("name").cloned()));
            let qt = crate::way_metadata::wikidata(&w.tags, rel);
            let river_id = crate::way_metadata::river_id(&w.tags, rel);
            let side_km = distances[positions[&junction]].distance_m / 1000.;
            children.push(json!({"way_id":w.id,"kind":"tributary","label":label,"junction_node_id":junction,
                "junction_km":project(side_km,total,outlet,inlet),"junction_lon":n.lon,"junction_lat":n.lat,
                "side_distance_km":side_km,"way_ids":[w.id],"side_route_index":route_index(&parent.side_paths,junction),
                "relation_id":rel.map(|r|r.id),"wikidata_id":qt,"river_id":river_id,"waterway_type":w.tags.get("waterway"),
                "path_node_ids":w.nodes,"name_source":if !tag(&w.tags,"name").is_empty(){Some("way")}else if label.as_ref().is_some_and(|s|!s.is_empty()){Some("relation")}else{None},"underground":false}));
            assigned_ways.insert(w.id);
        }
        frames.push(Frame {
            parent_index,
            event_owner: r.event_owners[parent_index],
            child_owner: r.child_owners[parent_index],
            side_nodes: order,
            distances,
            total_m: total,
            outlet_km: outlet,
            inlet_km: inlet,
            side_paths: parent.side_paths,
            routes,
            point_events,
            children,
            existing_event_kms: parent.existing_event_kms,
            existing_child_kms: parent.existing_child_kms,
        });
    }
    Ok(json!({"schema_version":1,"frames":frames}))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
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
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct External {
    parent_index: usize,
    passages: Vec<Vec<Passage>>,
    projected_events: Vec<Value>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Finish {
    schema_version: u32,
    mode: String,
    frames: Vec<Frame>,
    external: Vec<External>,
    assigned_events: Vec<Identity>,
}
fn event_identity(e: &Value) -> Result<Identity, String> {
    let t = e
        .get("object_type")
        .and_then(Value::as_str)
        .ok_or("missing feature object type")?;
    let id = e.get("osm_id").ok_or("missing feature object ID")?;
    Ok(Identity {
        object_type: t.into(),
        osm_id: if id.is_null() {
            None
        } else {
            Some(id.as_i64().ok_or("invalid feature object ID")?)
        },
    })
}
fn station(e: &Value, key: &str) -> Result<f64, String> {
    let v = e
        .get(key)
        .and_then(Value::as_f64)
        .ok_or("invalid side event station")?;
    if !v.is_finite() {
        return Err("non-finite side event station".into());
    }
    Ok(v)
}
fn order(mut kms: Vec<f64>) -> Result<Vec<usize>, String> {
    if kms.iter().any(|k| !k.is_finite()) {
        return Err("non-finite side feature order".into());
    }
    let mut indices: Vec<_> = (0..kms.len()).collect();
    indices.sort_by(|a, b| kms[*a].partial_cmp(&kms[*b]).unwrap());
    kms.clear();
    Ok(indices)
}
fn finish(r: Finish) -> Result<Value, String> {
    if r.schema_version != 41 || r.mode != "finish" || r.frames.len() != r.external.len() {
        return Err("invalid side assembly finish".into());
    }
    let mut assigned: HashSet<_> = r.assigned_events.into_iter().collect();
    let mut plans = vec![];
    let mut event_state: HashMap<usize, Vec<f64>> = HashMap::new();
    let mut child_state: HashMap<usize, Vec<f64>> = HashMap::new();
    let mut seen_parents = HashSet::new();
    for (f, x) in r.frames.into_iter().zip(r.external) {
        if f.parent_index != x.parent_index
            || !seen_parents.insert(f.parent_index)
            || f.routes.len() != x.passages.len()
            || f.total_m == 0.
            || !f.total_m.is_finite()
        {
            return Err("invalid side feature frame".into());
        }
        let mut events = vec![];
        for (index, (route, passages)) in f.routes.iter().zip(x.passages).enumerate() {
            for p in passages {
                let identity = Identity {
                    object_type: p.object_type.clone(),
                    osm_id: Some(p.osm_id),
                };
                if assigned.contains(&identity)
                    || (!matches!(
                        p.kind.as_str(),
                        "lake" | "pond" | "reservoir" | "basin" | "water"
                    ) && crate::raw::area_event_kind(&p.kind).is_none())
                    || p.upstream_km <= p.downstream_km
                {
                    continue;
                }
                if !p.upstream_km.is_finite() || !p.downstream_km.is_finite() {
                    return Err("invalid side passage station".into());
                }
                let low = route.total_m / 1000. - p.upstream_km;
                let high = route.total_m / 1000. - p.downstream_km;
                let middle = (low + high) / 2.;
                let side_km = if index == 0 {
                    middle
                } else {
                    let side = &f.side_paths[index - 1];
                    let start = side.start_distance_km;
                    let span = side.end_distance_km - start;
                    start + middle * 1000. / route.total_m * span
                };
                let label = p.label.as_ref().filter(|s| !s.is_empty()).map_or(
                    if crate::raw::area_event_kind(&p.kind).is_some() {
                        ""
                    } else {
                        p.kind.as_str()
                    },
                    String::as_str,
                );
                let mut event = point(
                    None,
                    project(side_km, f.total_m, f.outlet_km, f.inlet_km),
                    crate::raw::area_event_kind(&p.kind).unwrap_or("waterbody"),
                    label,
                    &p.object_type,
                    Some(p.osm_id),
                );
                event["match_method"] = json!(p.match_method);
                event["matched_node_ids"] = json!(p.matched_node_ids);
                event["matched_km_range"] = json!([low, high]);
                event["side_distance_km"] = json!(side_km);
                event["side_route_index"] = json!(index.checked_sub(1));
                events.push(event);
                assigned.insert(identity);
                let _ = (p.downstream_node_id, p.upstream_node_id);
            }
        }
        for event in f.point_events {
            let id = event_identity(&event)?;
            if !assigned.contains(&id) {
                assigned.insert(id);
                events.push(event);
            }
        }
        let side_nodes: HashSet<_> = f.side_nodes.into_iter().collect();
        for mut e in x.projected_events {
            let id = event_identity(&e)?;
            let matched: Vec<i64> = serde_json::from_value(
                e.get("matched_node_ids")
                    .ok_or("missing feature matches")?
                    .clone(),
            )
            .map_err(|e| e.to_string())?;
            if assigned.contains(&id)
                || (!matched.is_empty() && !matched.iter().any(|n| side_nodes.contains(n)))
            {
                continue;
            }
            let physical = station(&e, "km")?;
            e["side_distance_km"] = json!(physical);
            e["side_route_index"] =
                json!(matched.iter().find_map(|n| route_index(&f.side_paths, *n)));
            e["km"] = json!(project(physical, f.total_m, f.outlet_km, f.inlet_km));
            events.push(e);
            assigned.insert(id);
        }
        let mut event_kms = event_state
            .entry(f.event_owner)
            .or_insert(f.existing_event_kms)
            .clone();
        event_kms.extend(
            events
                .iter()
                .map(|e| station(e, "km"))
                .collect::<Result<Vec<_>, _>>()?,
        );
        let mut child_kms = child_state
            .entry(f.child_owner)
            .or_insert(f.existing_child_kms)
            .clone();
        child_kms.extend(
            f.children
                .iter()
                .map(|e| station(e, "junction_km"))
                .collect::<Result<Vec<_>, _>>()?,
        );
        let event_order = order(event_kms.clone())?;
        let child_order = order(child_kms.clone())?;
        event_state.insert(
            f.event_owner,
            event_order.iter().map(|i| event_kms[*i]).collect(),
        );
        child_state.insert(
            f.child_owner,
            child_order.iter().map(|i| child_kms[*i]).collect(),
        );
        plans.push(json!({"parent_index":f.parent_index,"events":events,"event_order":event_order,"child_order":child_order}));
    }
    Ok(json!({"schema_version":1,"plans":plans}))
}
/// Build the same validated request without materializing full dataset JSON.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RetainedOptions {
    main_nodes: Vec<i64>,
    main_way_ids: Vec<i64>,
    parents: Vec<Parent>,
    side_node_orders: Vec<Vec<i64>>,
    event_owners: Vec<usize>,
    child_owners: Vec<usize>,
    assigned_events: Vec<Identity>,
    feature_specs: Vec<path_events::Spec>,
    sum_mode: main_path::SumMode,
}
pub(crate) fn retained(
    data: &crate::pbf::Imported,
    graph_edges: &Value,
    native: Option<&crate::graph::GraphResponse>,
    mut memberships: std::collections::BTreeMap<i64, Vec<i64>>,
    options: Value,
) -> Result<Value, String> {
    let options: RetainedOptions = serde_json::from_value(options).map_err(|e| e.to_string())?;
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    // Only interior side nodes are queried for point features or junctions.
    // A tributary must end at one of these nodes. Preserve source way order.
    let interior: HashSet<i64> = options
        .parents
        .iter()
        .zip(&options.side_node_orders)
        .filter(|(p, _)| p.kind == "side_stream" && p.path.len() >= 3)
        .flat_map(|(_, ids)| ids.iter().copied())
        .collect();
    let mut selected = HashMap::new();
    let mut ways = Vec::new();
    for &id in &order.ways {
        let w = &data.ways[&id];
        if !w.nodes.last().is_some_and(|n| interior.contains(n))
            || !crate::shared_data::flowing_kind(crate::raw::tag(&w.tags, "waterway"), false)
        {
            continue;
        }
        if let Some(ids) = memberships.remove(&id) {
            selected.insert(id, ids);
        }
        ways.push(Way {
            id,
            nodes: w.nodes.to_vec(),
            tags: w.tags.strings().collect(),
        });
    }
    drop(memberships);
    let relation_ids: HashSet<i64> = selected.values().flatten().copied().collect();
    let edges = if let Some(g) = native {
        // Distance queries only walk the parent paths and their alternatives.
        let steps: HashSet<_> = options
            .parents
            .iter()
            .flat_map(|p| std::iter::once(&p.path).chain(p.side_paths.iter().map(|r| &r.node_ids)))
            .flat_map(|path| path.windows(2).map(|p| key(p[0], p[1])))
            .collect();
        g.edges
            .iter()
            .filter(|e| steps.contains(&key(e.nodes[0], e.nodes[1])))
            .map(|e| Edge {
                a: e.nodes[0],
                b: e.nodes[1],
                length_m: e.length_m,
            })
            .collect()
    } else {
        crate::model_branches::array(graph_edges)?
            .iter()
            .map(|edge| {
                use crate::model_branches::{id, number};
                Ok(Edge {
                    a: id(&edge["nodes"][0])?,
                    b: id(&edge["nodes"][1])?,
                    length_m: number(&edge["length_m"])?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?
    };
    prepare(Prepare {
        schema_version: 41,
        mode: "prepare".into(),
        memberships: selected,
        edges,
        main_nodes: options.main_nodes,
        main_way_ids: options.main_way_ids,
        parents: options.parents,
        side_node_orders: options.side_node_orders,
        event_owners: options.event_owners,
        child_owners: options.child_owners,
        assigned_events: options.assigned_events,
        feature_specs: options.feature_specs,
        sum_mode: options.sum_mode,
        // prepare indexes these records by ID. Feature iteration follows
        // side_node_orders, independently of the dataset insertion order.
        nodes: interior
            .into_iter()
            .filter_map(|id| {
                let n = data.nodes.get(&id)?;
                Some(Node {
                    id,
                    lon: n.lon,
                    lat: n.lat,
                    tags: data
                        .node_tags
                        .get(&id)
                        .map(|tags| tags.strings().collect())
                        .unwrap_or_default(),
                })
            })
            .collect(),
        ways,
        relations: order
            .relations
            .iter()
            .filter(|id| relation_ids.contains(*id))
            .map(|id| {
                let r = &data.relations[id];
                crate::way_metadata::Relation {
                    id: *id,
                    tags: r.tags.strings().collect(),
                }
            })
            .collect(),
    })
}

pub fn run() -> Result<Value, String> {
    let value: Value = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    match value.get("mode").and_then(Value::as_str) {
        Some("prepare") => prepare(serde_json::from_value(value).map_err(|e| e.to_string())?),
        Some("finish") => finish(serde_json::from_value(value).map_err(|e| e.to_string())?),
        _ => Err("unknown side feature assembly mode".into()),
    }
}
