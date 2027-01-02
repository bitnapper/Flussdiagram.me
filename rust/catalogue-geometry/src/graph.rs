//! Graph construction; main selection is a separate migration boundary.
use super::*;
use crate::proj_geod::Runtime;
use geographiclib_rs::{Geodesic, InverseGeodesic};
use raw::{tag, RawWay, Relation};

#[path = "main_course_repair.rs"]
pub(super) mod repair;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct GraphRequest {
    schema_version: u32,
    #[serde(default)]
    geodesic_runtime: Option<Runtime>,
    river_id: String,
    nodes: Vec<Node>,
    ways: Vec<RawWay>,
    relations: Vec<Relation>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PbfGraphRequest {
    schema_version: u32,
    #[serde(default)]
    geodesic_runtime: Option<Runtime>,
    river_id: String,
    paths: Vec<String>,
    osmium_command: String,
    filters: Vec<String>,
    casefold: HashMap<char, String>,
    whitespace: String,
}
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Edge {
    pub(super) nodes: [i64; 2],
    pub(super) length_m: f64,
    // Most edges have a single source. Keep IDs sorted and unique without a tree per edge.
    pub(super) way_ids: Vec<i64>,
    pub(super) is_main: bool,
}
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Vote {
    pub(super) nodes: [i64; 2],
    pub(super) votes: usize,
}
#[derive(Clone, Serialize, Deserialize, Default)]
#[serde(deny_unknown_fields)]
pub(crate) struct MainWayParts {
    direct: Vec<i64>,
    included: Vec<i64>,
    excluded: Vec<i64>,
}
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct GraphResponse {
    pub(super) schema_version: u32,
    pub(super) node_order: Vec<i64>,
    // First occurrence, including orientation, reconstructs adjacency order.
    pub(super) edges: Vec<Edge>,
    pub(super) directed_votes: Vec<Vote>,
    pub(super) main_way_ids: BTreeSet<i64>,
    pub(super) main_edge_keys: BTreeSet<[i64; 2]>,
    pub(super) main_edge_order: Vec<[i64; 2]>,
    pub(super) main_way_parts: Option<MainWayParts>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    main_course_repairs: Vec<repair::Repair>,
    // Only the local model builder needs this. Keep the graph protocol unchanged.
    #[serde(skip)]
    pub(super) empty_main_reason: Option<&'static str>,
}
impl GraphResponse {
    // Only the small metadata used by the remaining JSON adapters is retained.
    pub(crate) fn model_metadata(&self) -> serde_json::Value {
        let mut v = serde_json::json!({"main_way_ids":self.main_way_ids,"main_way_parts":self.main_way_parts,
            "main_edge_keys":self.main_edge_keys});
        if !self.main_course_repairs.is_empty() {
            v["main_course_repairs"] = serde_json::json!(self.main_course_repairs);
        }
        v
    }
}
fn key(a: i64, b: i64) -> [i64; 2] {
    if a < b {
        [a, b]
    } else {
        [b, a]
    }
}
fn way_identity(id: &str) -> bool {
    let b = id.as_bytes();
    b.len() >= 2
        && b[0] == b'W'
        && matches!(b[1], b'1'..=b'9')
        && b[2..].iter().all(u8::is_ascii_digit)
}
pub(super) fn matches_relation(r: &Relation, id: &str) -> bool {
    let wd = tag(&r.tags, "wikidata");
    if wd.is_empty() {
        id == format!("R{}", r.id)
    } else {
        id == wd
    }
}
pub(crate) fn main_member_role(role: &str) -> bool {
    !matches!(role, "side_stream" | "anabranch" | "tributary")
}

pub(crate) fn main_ids(
    data: &pbf::Imported,
    id: &str,
    order: &pbf::DatasetOrder,
) -> (BTreeSet<i64>, Option<MainWayParts>) {
    let mut named = BTreeSet::new();
    if way_identity(id) || id.starts_with('Q') {
        let related = data
            .relations
            .values()
            .filter(|r| raw::waterway(r))
            .flat_map(|r| raw::walk(r.id, &data.relations, false).0)
            .collect();
        for (identity, ids) in raw::named_components(&data.ways, &related) {
            if identity == id {
                named.extend(ids);
            }
        }
        if way_identity(id) {
            return (named, None);
        }
    }
    let mut parts = MainWayParts {
        direct: order
            .ways
            .iter()
            .filter(|wid| tag(&data.ways[wid].tags, "wikidata") == id)
            .copied()
            .collect(),
        ..MainWayParts::default()
    };
    parts.direct.extend(named);
    let mut direct: BTreeSet<_> = parts.direct.iter().copied().collect();
    let (mut included, mut excluded) = (BTreeSet::new(), BTreeSet::new());
    for r in order
        .relations
        .iter()
        .map(|rid| &data.relations[rid])
        .filter(|r| raw::waterway(r) && matches_relation(r, id))
    {
        for m in &r.members {
            if m.kind != "way" {
                continue;
            }
            if let Some(wid) = m.r#ref {
                if !main_member_role(m.role.as_deref().unwrap_or("")) {
                    if excluded.insert(wid) {
                        parts.excluded.push(wid);
                    }
                } else {
                    if included.insert(wid) {
                        parts.included.push(wid);
                    }
                }
            }
        }
    }
    direct.retain(|id| !excluded.contains(id));
    direct.extend(included);
    (direct, Some(parts))
}
pub(super) fn build(
    data: &pbf::Imported,
    id: &str,
    runtime: Option<&Runtime>,
) -> Result<GraphResponse, String> {
    if id.is_empty() {
        return Err("river_id must not be empty".into());
    }
    let order = data.order.as_ref().ok_or("missing way insertion order")?;
    let (mut main_way_ids, mut main_way_parts) = main_ids(data, id, order);
    let relation_ids: Vec<_> = data
        .relations
        .values()
        .filter(|r| raw::waterway(r) && matches_relation(r, id))
        .map(|r| r.id)
        .collect();
    let repair_relation = match relation_ids.as_slice() {
        [relation] => Some(*relation),
        _ => None,
    };
    let mut adjacent = HashMap::<i64, Vec<i64>>::new();
    for way in data.ways.values().filter(|w| repair::usable(w)) {
        for node in [way.nodes.first(), way.nodes.last()].into_iter().flatten() {
            adjacent.entry(*node).or_default().push(way.id);
        }
    }
    let members: HashSet<_> = data
        .relations
        .values()
        .filter(|r| raw::waterway(r))
        .flat_map(|r| &r.members)
        .filter(|m| m.kind == "way")
        .filter_map(|m| m.r#ref)
        .collect();
    let main_course_repairs = repair::extend(
        data,
        id,
        &main_way_ids,
        repair_relation,
        |node| adjacent.get(&node).cloned().unwrap_or_default(),
        |wid| members.contains(&wid),
    );
    drop((adjacent, members));
    for repaired in &main_course_repairs {
        main_way_ids.insert(repaired.way_id);
        if let Some(parts) = main_way_parts.as_mut() {
            parts.included.push(repaired.way_id);
        }
    }
    let mut inferred = HashSet::new();
    for r in data.relations.values().filter(|r| {
        raw::waterway(r) && matches_relation(r, id) && raw::flowing(tag(&r.tags, "waterway"))
    }) {
        for m in &r.members {
            if m.kind == "way" && matches!(m.role.as_deref().unwrap_or(""), "" | "main_stream") {
                if let Some(w) = m.r#ref.and_then(|wid| data.ways.get(&wid)) {
                    if raw::untyped(&w.tags) {
                        inferred.insert(w.id);
                    }
                }
            }
        }
    }
    let mut result = GraphResponse {
        schema_version: 1,
        node_order: Vec::new(),
        edges: Vec::new(),
        directed_votes: Vec::new(),
        main_way_ids,
        main_edge_keys: BTreeSet::new(),
        main_edge_order: Vec::new(),
        main_way_parts,
        main_course_repairs,
        empty_main_reason: None,
    };
    let mut supported_main = false;
    let mut missing_main_nodes = false;
    let (mut edge_indices, mut vote_indices) = (
        HashMap::<[i64; 2], usize>::new(),
        HashMap::<[i64; 2], usize>::new(),
    );
    let mut seen_nodes = HashSet::new();
    let geod = Geodesic::wgs84();
    let exact = runtime.map(Runtime::open).transpose()?;
    for wid in &order.ways {
        let w = &data.ways[wid];
        let main = result.main_way_ids.contains(wid);
        let waterway = tag(&w.tags, "waterway");
        if !(crate::shared_data::flowing_kind(waterway, main) || (main && inferred.contains(wid))) {
            continue;
        }
        supported_main |= main;
        for pair in w.nodes.windows(2) {
            let (a, b) = (pair[0], pair[1]);
            if a == b {
                continue;
            }
            let (Some(start), Some(end)) = (data.nodes.get(&a), data.nodes.get(&b)) else {
                missing_main_nodes |= main;
                continue;
            };
            let length: f64 = if let Some(exact) = &exact {
                exact.distance(start.lon, start.lat, end.lon, end.lat)?
            } else {
                geod.inverse(start.lat, start.lon, end.lat, end.lon)
            };
            if !length.is_finite() {
                return Err(format!("invalid coordinates on way {wid}"));
            }
            for n in [a, b] {
                if seen_nodes.insert(n) {
                    result.node_order.push(n);
                }
            }
            let k = key(a, b);
            if let Some(index) = edge_indices.get(&k) {
                let edge = &mut result.edges[*index];
                if let Err(at) = edge.way_ids.binary_search(wid) {
                    edge.way_ids.insert(at, *wid);
                }
                edge.is_main |= main;
                edge.length_m = edge.length_m.min(length.abs());
            } else {
                edge_indices.insert(k, result.edges.len());
                result.edges.push(Edge {
                    nodes: [a, b],
                    length_m: length.abs(),
                    way_ids: vec![*wid],
                    is_main: main,
                });
            }
            if let Some(index) = vote_indices.get(&[a, b]) {
                result.directed_votes[*index].votes += 1;
            } else {
                vote_indices.insert([a, b], result.directed_votes.len());
                result.directed_votes.push(Vote {
                    nodes: [a, b],
                    votes: 1,
                });
            }
            if main && result.main_edge_keys.insert(k) {
                result.main_edge_order.push(k);
            }
        }
    }
    if result.main_edge_keys.is_empty() {
        // A missing member can itself be the only supported way. Never infer
        // an unsupported waterway from a partial set of relation members.
        result.empty_main_reason = if missing_main_nodes
            || result
                .main_way_ids
                .iter()
                .any(|id| !data.ways.contains_key(id))
        {
            Some("incomplete_extract")
        } else if !supported_main && !result.main_way_ids.is_empty() {
            Some("unsupported_waterway")
        } else {
            None
        };
    }
    Ok(result)
}
pub(super) fn run(pbf: bool) -> Result<GraphResponse, String> {
    if pbf {
        let input: PbfGraphRequest =
            crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
        if !matches!(input.schema_version, 7 | 33)
            || (input.schema_version == 33) != input.geodesic_runtime.is_some()
        {
            return Err(
                "PBF graph requires legacy schema 7 or exact schema 33 with runtime".into(),
            );
        }
        let mut data = pbf::read(input.paths, &input.osmium_command, &input.filters, true)?;
        let spaces = input.whitespace.chars().collect();
        for w in data.ways.values_mut() {
            w.name_key = pbf::normalize(tag(&w.tags, "name"), &input.casefold, &spaces).into();
        }
        return build(&data, &input.river_id, input.geodesic_runtime.as_ref());
    }
    let input: GraphRequest = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    if !matches!(input.schema_version, 6 | 32)
        || (input.schema_version == 32) != input.geodesic_runtime.is_some()
    {
        return Err("graph requires legacy schema 6 or exact schema 32 with runtime".into());
    }
    let mut data = pbf::Imported {
        nodes: Default::default(),
        ways: Default::default(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: Some(pbf::DatasetOrder::default()),
    };
    for n in input.nodes {
        if !n.lat.is_finite() || !n.lon.is_finite() || n.lat.abs() > 90.0 {
            return Err("invalid node coordinate".into());
        }
        if data.nodes.insert(n.id, n).is_some() {
            return Err("duplicate node ID".into());
        }
    }
    for w in input.ways {
        data.order.as_mut().unwrap().ways.push(w.id);
        if data.ways.insert(w.id, w).is_some() {
            return Err("duplicate way ID".into());
        }
    }
    for r in input.relations {
        data.order.as_mut().unwrap().relations.push(r.id);
        if data.relations.insert(r.id, r).is_some() {
            return Err("duplicate relation ID".into());
        }
    }
    build(&data, &input.river_id, input.geodesic_runtime.as_ref())
}

#[test]
fn way_identity_requires_the_first_id_of_the_same_name_component() {
    let ways = [
        (1, "other", [1, 2]),
        (2, "river", [2, 3]),
        (3, "river", [4, 5]),
        (4, "river", [3, 4]),
        (5, "river", [6, 7]),
    ]
    .into_iter()
    .map(|(id, name, nodes)| {
        (
            id,
            RawWay {
                id,
                nodes: nodes.into_iter().collect(),
                tags: std::sync::Arc::new(raw::Tags::from([("waterway".into(), "stream".into())])),
                name_key: name.into(),
            },
        )
    })
    .collect();
    let data = pbf::Imported {
        ways,
        nodes: Default::default(),
        relations: HashMap::new(),
        node_tags: HashMap::new(),
        tag_orders: None,
        order: None,
    };
    let order = pbf::DatasetOrder::default();
    assert_eq!(main_ids(&data, "W2", &order).0, BTreeSet::from([2, 3, 4]));
    assert_eq!(main_ids(&data, "W5", &order).0, BTreeSet::from([5]));
    for id in ["W3", "W9", "W9999999999999999999999999999999"] {
        assert!(main_ids(&data, id, &order).0.is_empty());
    }
}
