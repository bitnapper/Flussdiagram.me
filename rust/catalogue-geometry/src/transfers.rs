//! Directed relation transfers, including exact graph metric and external identity.
use crate::branch_geometry::{side, Node};
use crate::main_path::{sum, SumMode};
use crate::proj_geod::Runtime;
use crate::side_paths::{shortest, Edge, Graph};
use crate::{id_order::IdSet, node_store::Nodes, raw::Tags};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet, VecDeque};

struct WayRef<'a> {
    id: i64,
    nodes: &'a [i64],
    tags: &'a Tags,
}
type Ways<'a> = HashMap<i64, WayRef<'a>>;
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
    valid: bool,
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
pub(crate) struct Iteration {
    pub(crate) relation_id: i64,
    pub(crate) way_ids: Vec<i64>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Distance {
    pub(crate) node: i64,
    pub(crate) distance_m: f64,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Frame {
    relation_id: i64,
    node_order: Vec<i64>,
    edges: Vec<Edge>,
    components: Vec<Vec<i64>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct View {
    relation_id: i64,
    components: Vec<Vec<i64>>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    mode: String,
    path: Vec<i64>,
    main_way_ids: Vec<i64>,
    distances: Vec<Distance>,
    river_name: String,
    nodes: Vec<Node>,
    ways: Vec<Way>,
    relations: Vec<Relation>,
    way_iteration: Vec<Iteration>,
    geodesic_runtime: Runtime,
    sum_mode: SumMode,
    graphs: Vec<Frame>,
    views: Vec<View>,
}
#[derive(Clone, Serialize)]
struct External {
    node_id: i64,
    object_type: &'static str,
    osm_id: i64,
    name: Option<String>,
    wikidata_id: Option<String>,
    waterway_type: Option<String>,
    role: &'static str,
}
fn truth(v: Option<&impl AsRef<str>>) -> bool {
    v.is_some_and(|s| !s.as_ref().is_empty())
}
fn or(a: Option<&crate::raw::TagText>, b: Option<&crate::raw::TagText>) -> Option<String> {
    if truth(a) {
        a.map(ToString::to_string)
    } else {
        b.map(ToString::to_string)
    }
}
fn flowing(t: &Tags, main: bool) -> bool {
    crate::shared_data::flowing_kind(t.get("waterway").map(|v| v.as_str()).unwrap_or(""), main)
}
fn relation_type(t: &Tags) -> bool {
    t.get("type").map(|v| v.as_str()) == Some("waterway") || t.contains_key("waterway")
}
fn member_ids(rel: &Relation, ways: &Ways<'_>) -> Result<HashSet<i64>, String> {
    let mut ids = HashSet::new();
    for m in &rel.members {
        if m.object_type.as_deref() != Some("way") {
            continue;
        }
        if !m.valid {
            return Err("invalid transfer member reference".into());
        }
        if let Some(id) = m.reference {
            if ways.contains_key(&id) {
                ids.insert(id);
            }
        }
    }
    Ok(ids)
}
fn components(g: &Graph) -> Vec<Vec<i64>> {
    let mut seen = HashSet::new();
    let mut output = vec![];
    for &start in &g.order {
        if !seen.insert(start) {
            continue;
        }
        let mut members = vec![start];
        let mut queue = VecDeque::from([start]);
        while let Some(n) = queue.pop_front() {
            for &next in g.successors(&n).iter().chain(g.predecessors(&n)) {
                if seen.insert(next) {
                    members.push(next);
                    queue.push_back(next);
                }
            }
        }
        output.push(members);
    }
    output
}
fn prepare(r: &mut Request, nodes: &Nodes, ways: &Ways) -> Result<Vec<Frame>, String> {
    if !r.graphs.is_empty() || !r.views.is_empty() {
        return Err("unexpected transfer prepare frames".into());
    }
    let geod = r.geodesic_runtime.open()?;
    let mut iteration = HashMap::new();
    for entry in std::mem::take(&mut r.way_iteration) {
        if iteration.insert(entry.relation_id, entry.way_ids).is_some() {
            return Err("duplicate relation iteration".into());
        }
    }
    let main: HashSet<_> = r.main_way_ids.iter().copied().collect();
    let relations = &mut r.relations;
    relations.sort_by_key(|rel| rel.id);
    let mut ids = HashSet::new();
    let mut frames = vec![];
    for rel in relations {
        if !ids.insert(rel.id) {
            return Err("duplicate relation".into());
        }
        if !relation_type(&rel.tags) {
            continue;
        }
        let all = member_ids(rel, ways)?;
        let expected: HashSet<_> = all.difference(&main).copied().collect();
        let order = iteration
            .remove(&rel.id)
            .ok_or("missing transfer Way order")?;
        if order.len() != expected.len()
            || order.iter().copied().collect::<HashSet<_>>() != expected
        {
            return Err("invalid transfer Way iteration evidence".into());
        }
        if all.is_empty() || expected.is_empty() {
            continue;
        }
        let mut graph = Graph::default();
        for id in order {
            let way = &ways[&id];
            if !flowing(way.tags, false) {
                continue;
            }
            for p in way.nodes.windows(2) {
                let a = p[0];
                let b = p[1];
                if a == b {
                    continue;
                }
                let (Some(na), Some(nb)) = (nodes.get(&a), nodes.get(&b)) else {
                    continue;
                };
                let length_m = geod.distance(na.lon, na.lat, nb.lon, nb.lat)?;
                graph.add(Edge {
                    a,
                    b,
                    length_m,
                    way_ids: vec![id],
                });
            }
        }
        if !graph.order.is_empty() {
            let comps = components(&graph);
            frames.push(Frame {
                relation_id: rel.id,
                node_order: graph.order,
                edges: graph.edges,
                components: comps,
            });
        }
    }
    if !iteration.is_empty() {
        return Err("unknown transfer iteration relation".into());
    }
    Ok(frames)
}
fn relation_for<'a>(
    way: &WayRef<'_>,
    relations: &'a HashMap<i64, Relation>,
    index: &HashMap<i64, Vec<i64>>,
) -> Option<&'a Relation> {
    let mut counts = HashMap::new();
    for id in index.get(&way.id).into_iter().flatten() {
        *counts.entry(*id).or_insert(0usize) += 1;
    }
    counts
        .into_iter()
        .min_by_key(|(id, count)| {
            let rel = &relations[id];
            let q = rel.tags.get("wikidata");
            (
                !(truth(way.tags.get("wikidata")) && q == way.tags.get("wikidata")),
                !truth(q),
                std::cmp::Reverse(*count),
                !truth(rel.tags.get("name")),
                *id,
            )
        })
        .map(|(id, _)| &relations[&id])
}
fn external(
    node: i64,
    all: &HashSet<i64>,
    main: &HashSet<i64>,
    ways: &Ways<'_>,
    relations: &HashMap<i64, Relation>,
    index: &HashMap<i64, Vec<i64>>,
) -> Option<External> {
    let mut choices = vec![];
    for w in ways.values() {
        if all.contains(&w.id)
            || main.contains(&w.id)
            || !w.nodes.contains(&node)
            || !flowing(w.tags, true)
        {
            continue;
        }
        let rel = relation_for(w, relations, index);
        let tags = rel.map(|r| &r.tags).unwrap_or(w.tags);
        let name = or(tags.get("name"), w.tags.get("name"));
        let q = or(tags.get("wikidata"), w.tags.get("wikidata"));
        choices.push((
            !truth(q.as_ref()),
            !truth(name.as_ref()),
            w.id,
            External {
                node_id: node,
                object_type: if rel.is_some() { "relation" } else { "way" },
                osm_id: rel.map(|r| r.id).unwrap_or(w.id),
                name,
                wikidata_id: q,
                waterway_type: or(tags.get("waterway"), w.tags.get("waterway")),
                role: "",
            },
        ));
    }
    choices
        .into_iter()
        .min_by_key(|c| (c.0, c.1, c.2))
        .map(|c| c.3)
}
fn finish(r: Request, nodes: &Nodes, ways: &Ways) -> Result<Value, String> {
    let main: HashSet<_> = r.main_way_ids.into_iter().collect();
    let main_nodes: HashSet<_> = r.path.iter().copied().collect();
    let mut distances = HashMap::new();
    for d in r.distances {
        if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
            return Err("invalid transfer distance".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate relation".into());
        }
    }
    let mut index: HashMap<i64, Vec<i64>> = HashMap::new();
    for rel in relations.values() {
        if relation_type(&rel.tags) {
            let mut ids = HashSet::new();
            for m in &rel.members {
                if m.object_type.as_deref() == Some("way") {
                    if !m.valid {
                        return Err("invalid index member".into());
                    }
                    if let Some(id) = m.reference {
                        ids.insert(id);
                    }
                }
            }
            for id in ids {
                index.entry(id).or_default().push(rel.id);
            }
        }
    }
    let mut views = HashMap::new();
    for v in r.views {
        if views.insert(v.relation_id, v.components).is_some() {
            return Err("duplicate transfer view".into());
        }
    }
    let mut branches = vec![];
    let mut consumed: BTreeSet<i64> = BTreeSet::new();
    let mut previous = None;
    for frame in r.graphs {
        if previous.is_some_and(|id| id >= frame.relation_id) {
            return Err("unordered transfer frames".into());
        }
        previous = Some(frame.relation_id);
        let rel = relations
            .get(&frame.relation_id)
            .ok_or("unknown transfer frame relation")?;
        let all = member_ids(rel, ways)?;
        let mut graph = Graph::default();
        for n in &frame.node_order {
            if !nodes.contains_key(n) || graph.contains(n) {
                return Err("invalid transfer node order".into());
            }
            graph.node(*n);
        }
        for e in frame.edges {
            if !e.length_m.is_finite()
                || e.length_m < 0.0
                || e.way_ids.is_empty()
                || graph.lookup.contains_key(&(e.a, e.b))
                || !graph.contains(&e.a)
                || !graph.contains(&e.b)
                || e.way_ids.iter().any(|id| {
                    !all.contains(id)
                        || main.contains(id)
                        || !ways.contains_key(id)
                        || !flowing(ways[id].tags, false)
                        || !ways[id]
                            .nodes
                            .windows(2)
                            .any(|p| p[0] == e.a && p[1] == e.b)
                })
            {
                return Err("invalid transfer graph edge evidence".into());
            }
            graph.add(e);
        }
        let view = views.remove(&rel.id).ok_or("missing transfer views")?;
        if view.len() != frame.components.len() {
            return Err("invalid transfer view count".into());
        }
        let mut partition = HashSet::new();
        for (members, order) in frame.components.into_iter().zip(view) {
            let allowed: HashSet<_> = members.iter().copied().collect();
            if allowed.len() != members.len()
                || order.len() != allowed.len()
                || order.iter().copied().collect::<HashSet<_>>() != allowed
                || members
                    .iter()
                    .any(|n| !graph.contains(n) || !partition.insert(*n))
            {
                return Err("invalid transfer component partition".into());
            }
            let mut comp = Graph::default();
            for &n in &order {
                comp.node(n);
            }
            for &a in &order {
                for &b in graph.successors(&a) {
                    if !allowed.contains(&b) {
                        return Err("cross-component transfer edge".into());
                    }
                    comp.add(graph.edges[graph.lookup[&(a, b)]].clone());
                }
            }
            let mut contacts = vec![];
            for &n in allowed.intersection(&main_nodes) {
                if comp
                    .predecessors(&n)
                    .iter()
                    .any(|p| !main_nodes.contains(p))
                {
                    contacts.push((n, "destination"));
                }
                if comp.successors(&n).iter().any(|p| !main_nodes.contains(p)) {
                    contacts.push((n, "source"));
                }
            }
            if contacts.len() != 1 {
                continue;
            }
            let (target, role) = contacts[0];
            let opposite_role = if role == "source" {
                "destination"
            } else {
                "source"
            };
            let mut opposite = vec![];
            let sorted: BTreeSet<_> = allowed.iter().copied().collect();
            for n in sorted {
                let mut roles = vec![];
                if comp.predecessors(&n).is_empty() {
                    roles.push("source");
                }
                if comp.successors(&n).is_empty() {
                    roles.push("destination");
                }
                if n == target {
                    roles.retain(|r| *r != role);
                }
                if roles.is_empty() {
                    continue;
                }
                if let Some(info) = external(n, &all, &main, ways, &relations, &index) {
                    for r in roles {
                        if r == opposite_role {
                            let mut info = info.clone();
                            info.role = r;
                            opposite.push(info);
                        }
                    }
                }
            }
            if opposite.is_empty() {
                continue;
            }
            if let Some(destination) = rel.tags.get("destination").filter(|s| !s.is_empty()) {
                if role == "source"
                    && !opposite
                        .iter()
                        .any(|c| c.name.as_deref() == Some(destination.as_str()))
                    && !truth(opposite[0].name.as_ref())
                {
                    opposite[0].name = Some(destination.to_string());
                }
            }
            let mut representative = vec![];
            let mut max_length = None;
            for c in &opposite {
                let (start, end) = if role == "source" {
                    (target, c.node_id)
                } else {
                    (c.node_id, target)
                };
                if let Some(path) = shortest(&comp, &allowed, start, end)? {
                    let length = sum(
                        path.windows(2).map(|p| comp.length(p[0], p[1])),
                        &r.sum_mode,
                    );
                    if max_length.is_none_or(|old| length > old) {
                        max_length = Some(length);
                        representative = path;
                    }
                }
            }
            if representative.len() < 2 {
                continue;
            }
            let ids: BTreeSet<_> = comp
                .edges
                .iter()
                .flat_map(|e| e.way_ids.iter().copied())
                .collect();
            consumed.extend(&ids);
            let id = ids
                .iter()
                .find(|id| ways[id].nodes.contains(&target))
                .or_else(|| ids.first())
                .copied()
                .ok_or("empty transfer Ways")?;
            let way = &ways[&id];
            let raw_name = or(rel.tags.get("name"), way.tags.get("name"));
            let label = raw_name.filter(|s| !s.is_empty() && s != &r.river_name);
            let q = or(rel.tags.get("wikidata"), way.tags.get("wikidata"));
            let river_id = q
                .as_ref()
                .filter(|s| !s.is_empty())
                .cloned()
                .unwrap_or_else(|| format!("R{}", rel.id));
            let km = *distances
                .get(&target)
                .ok_or("missing transfer junction distance")?
                / 1000.;
            let point = nodes.get(&target).ok_or("missing transfer junction")?;
            branches.push(json!({"way_id":id,"way_ids":ids,"relation_id":rel.id,"wikidata_id":q,"river_id":river_id,"kind":"transfer","label":label,"junction_node_id":target,"junction_km":km,"junction_lon":point.lon,"junction_lat":point.lat,"side":side(nodes,&r.path,target,&representative,&main_nodes)?,"waterway_type":or(rel.tags.get("waterway"),way.tags.get("waterway")),"ref":or(rel.tags.get("ref"),way.tags.get("ref")),"path_node_ids":representative,"path_length_km":max_length.unwrap()/1000.,"connections":[{"node_id":target,"km":km,"role":if role=="source"{"outlet"}else{"inlet"}}],"name_source":if truth(rel.tags.get("name")){"relation"}else{"way"},"transfer_role":role,"transfer_connections":opposite}));
        }
        if partition.len() != graph.order.len() {
            return Err("incomplete transfer partition".into());
        }
    }
    if !views.is_empty() {
        return Err("unknown transfer view".into());
    }
    Ok(json!({"schema_version":1,"branches":branches,"consumed_way_ids":consumed}))
}
pub(crate) struct RetainedOptions {
    pub path: Vec<i64>,
    pub main_way_ids: Vec<i64>,
    pub distances: Vec<Distance>,
    pub river_name: String,
    pub way_iteration: Vec<Iteration>,
    pub geodesic_runtime: Runtime,
    pub sum_mode: SumMode,
}

// Reproduce the filtered NetworkX iteration order directly on typed frames.
fn view(frame: &Frame) -> View {
    let components = frame
        .components
        .iter()
        .map(|ids| {
            let members = IdSet::from_iter(ids.iter().copied());
            if members.iter().count() * 2 < frame.node_order.len() {
                IdSet::from_iter(members.iter()).iter().collect()
            } else {
                let allowed: HashSet<_> = members.iter().collect();
                frame
                    .node_order
                    .iter()
                    .filter(|n| allowed.contains(n))
                    .copied()
                    .collect()
            }
        })
        .collect();
    View {
        relation_id: frame.relation_id,
        components,
    }
}

/// Keep explicit subset boundaries and share the way index and coordinates
/// across both phases. Only standalone calls serialize intermediate frames.
pub(crate) fn retained(
    data: &crate::pbf::Imported,
    options: RetainedOptions,
) -> Result<Value, String> {
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let nodes = crate::branch_geometry::coordinates(Vec::new(), Some(data))?;
    let mut ways = Ways::with_capacity(order.ways.len());
    for &id in &order.ways {
        let w = &data.ways[&id];
        if ways
            .insert(
                id,
                WayRef {
                    id,
                    nodes: &w.nodes,
                    tags: &w.tags,
                },
            )
            .is_some()
        {
            return Err("duplicate Way".into());
        }
    }
    let mut r = Request {
        schema_version: 34,
        mode: String::new(),
        path: options.path,
        main_way_ids: options.main_way_ids,
        distances: options.distances,
        river_name: options.river_name,
        way_iteration: options.way_iteration,
        geodesic_runtime: options.geodesic_runtime,
        sum_mode: options.sum_mode,
        graphs: Vec::new(),
        views: Vec::new(),
        nodes: Vec::new(),
        ways: Vec::new(),
        relations: order
            .relations
            .iter()
            .map(|id| {
                let r = &data.relations[id];
                Relation {
                    id: *id,
                    tags: r.tags.clone(),
                    members: r
                        .members
                        .iter()
                        .map(|m| Member {
                            object_type: Some(m.kind.clone()),
                            reference: m.r#ref,
                            valid: true,
                        })
                        .collect(),
                }
            })
            .collect(),
    };
    r.graphs = prepare(&mut r, &nodes, &ways)?;
    r.views = r.graphs.iter().map(view).collect();
    finish(r, &nodes, &ways)
}

pub fn run() -> Result<Value, String> {
    let mut r: Request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if r.schema_version != 34 {
        return Err("invalid transfer schema".into());
    }
    if !matches!(r.mode.as_str(), "prepare" | "finish") {
        return Err("invalid transfer mode".into());
    }
    let nodes = crate::branch_geometry::coordinates(std::mem::take(&mut r.nodes), None)?;
    let input = std::mem::take(&mut r.ways);
    let mut ways = Ways::with_capacity(input.len());
    for w in &input {
        if ways
            .insert(
                w.id,
                WayRef {
                    id: w.id,
                    nodes: &w.nodes,
                    tags: &w.tags,
                },
            )
            .is_some()
        {
            return Err("duplicate Way".into());
        }
    }
    if r.mode == "prepare" {
        let frames = prepare(&mut r, &nodes, &ways)?;
        Ok(json!({"schema_version":1,"graphs":frames}))
    } else {
        finish(r, &nodes, &ways)
    }
}
