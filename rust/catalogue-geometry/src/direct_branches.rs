//! Ordered direct main-stem branch selection and metadata/QA assembly.
use crate::{branch_geometry, branch_topology, way_metadata};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Way {
    id: i64,
    nodes: Vec<i64>,
    tags: way_metadata::Tags,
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
struct Distance {
    node: i64,
    distance_m: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Index {
    node: i64,
    index: i64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    schema_version: u32,
    nodes: Vec<branch_geometry::Node>,
    ways: Vec<Way>,
    relations: Vec<way_metadata::Relation>,
    memberships: HashMap<i64, Vec<i64>>,
    edges: Vec<Edge>,
    path: Vec<i64>,
    main_nodes: Vec<i64>,
    main_index: Vec<Index>,
    distances: Vec<Distance>,
    mouth: i64,
    main_name: String,
    main_way_ids: Vec<i64>,
    parent_way_ids: Vec<i64>,
    side_way_ids: Vec<i64>,
    transfer_way_ids: Vec<i64>,
}
fn key(a: i64, b: i64) -> (i64, i64) {
    if a < b {
        (a, b)
    } else {
        (b, a)
    }
}
fn build(r: Request) -> Result<Value, String> {
    build_with(r, None)
}
fn build_with(r: Request, retained: Option<&crate::pbf::Imported>) -> Result<Value, String> {
    if r.schema_version != 42 {
        return Err("invalid direct branch schema".into());
    }
    let nodes = crate::branch_geometry::coordinates(r.nodes, retained)?;
    let main: HashSet<_> = r.main_nodes.iter().copied().collect();
    if main.len() != r.main_nodes.len() {
        return Err("duplicate branch main node".into());
    }
    let mut index = HashMap::new();
    for i in r.main_index {
        if index.insert(i.node, i.index).is_some() {
            return Err("duplicate branch main index".into());
        }
    }
    let mut distances = HashMap::new();
    for d in r.distances {
        if !d.distance_m.is_finite() || distances.insert(d.node, d.distance_m).is_some() {
            return Err("invalid branch station".into());
        }
    }
    let mut relations = HashMap::new();
    for rel in r.relations {
        if relations.insert(rel.id, rel).is_some() {
            return Err("duplicate branch relation".into());
        }
    }
    if r.memberships
        .values()
        .flatten()
        .any(|id| !relations.contains_key(id))
    {
        return Err("unknown branch relation membership".into());
    }
    let mut edges = HashMap::new();
    for e in r.edges {
        if e.a == e.b || edges.insert(key(e.a, e.b), e.way_ids).is_some() {
            return Err("invalid branch graph edge".into());
        }
    }
    let excluded: HashSet<_> = r
        .main_way_ids
        .into_iter()
        .chain(r.parent_way_ids)
        .chain(r.side_way_ids)
        .chain(r.transfer_way_ids)
        .collect();
    let mut seen = HashSet::new();
    let mut branches = vec![];
    let mut suppressed = vec![];
    let mut incomplete = vec![];
    for w in r.ways {
        if !seen.insert(w.id) {
            return Err("duplicate direct way".into());
        }
        let kind_tag = w.tags.get("waterway").map_or("", String::as_str);
        if excluded.contains(&w.id) || !crate::shared_data::flowing_kind(kind_tag, false) {
            continue;
        }
        let mut route = vec![];
        for n in &w.nodes {
            if route.last() != Some(n) {
                route.push(*n);
            }
        }
        let Some((mut kind, junction, mut rejoin)) =
            branch_topology::classify(&route, &main, &index)?
        else {
            continue;
        };
        let missing: Vec<_> = if kind == "side_stream" {
            route
                .windows(2)
                .filter(|p| {
                    edges
                        .get(&key(p[0], p[1]))
                        .is_none_or(|ids| !ids.contains(&w.id))
                })
                .map(|p| [p[0], p[1]])
                .collect()
        } else {
            vec![]
        };
        let incomplete_path = !missing.is_empty();
        if incomplete_path {
            let unknown: BTreeSet<_> = route
                .iter()
                .filter(|n| !nodes.contains_key(n))
                .copied()
                .collect();
            incomplete.push(json!({"way_id":w.id,"missing_segments":missing,"node_ids":unknown}));
            kind = "waterway_contact";
            rejoin = None;
        }
        let Some(distance) = distances.get(&junction) else {
            continue;
        };
        if junction == r.mouth && rejoin.is_none() {
            suppressed.push(w.id);
            continue;
        }
        let relation = way_metadata::for_way(w.id, &w.tags, &r.memberships, &relations);
        let way_name = w.tags.get("name").filter(|s| !s.is_empty());
        let rel_name = relation
            .and_then(|r| r.tags.get("name"))
            .filter(|s| !s.is_empty());
        let label = rel_name
            .or(way_name)
            .filter(|s| !(kind == "side_stream" && ***s == r.main_name));
        let name_source = if rel_name.is_some() {
            Some("relation")
        } else if way_name.is_some() {
            Some("way")
        } else {
            None
        };
        let mut flags = vec![];
        if incomplete_path {
            flags.push("incomplete_side_stream_path");
        }
        if rel_name.is_some() && way_name.is_none() {
            flags.push("name_from_relation_missing_way_name");
        }
        let hits: HashSet<_> = route.iter().filter(|n| main.contains(n)).copied().collect();
        let contact = route.iter().position(|n| *n == junction).unwrap();
        if hits.len() == 1 && contact != 0 && contact != route.len() - 1 {
            flags.push("junction_in_way_interior");
        }
        let mut side = branch_geometry::side(&nodes, &r.path, junction, &route, &main)?;
        if hits.len() == 1
            && Some(&junction) != r.path.first()
            && Some(&junction) != r.path.last()
            && contact > 0
            && contact < route.len() - 1
        {
            let incoming: Vec<_> = route[..=contact].iter().rev().copied().collect();
            let incoming_side = branch_geometry::side(&nodes, &r.path, junction, &incoming, &main)?;
            let outgoing_side =
                branch_geometry::side(&nodes, &r.path, junction, &route[contact..], &main)?;
            if incoming_side.is_some() && outgoing_side.is_some() && incoming_side != outgoing_side
            {
                kind = "waterway_contact";
                side = incoming_side;
                flags.retain(|s| *s != "junction_in_way_interior");
            }
        }
        let ports = if kind == "side_stream" {
            branch_topology::connections(&route, &main, &distances)?
        } else {
            json!([])
        };
        let node = nodes
            .get(&junction)
            .ok_or("missing branch junction coordinate")?;
        branches.push(json!({"way_id":w.id,"kind":kind,"label":label,"junction_node_id":junction,
            "junction_km":distance/1000.,"junction_lon":node.lon,"junction_lat":node.lat,"side":side,
            "rejoin_node_id":rejoin,"rejoin_km":rejoin.and_then(|n|distances.get(&n)).map(|d|d/1000.),
            "waterway_type":w.tags.get("waterway"),"ref":w.tags.get("ref"),"way_ids":[w.id],
            "relation_id":relation.map(|r|r.id),"wikidata_id":way_metadata::wikidata(&w.tags,relation),
            "river_id":way_metadata::river_id(&w.tags,relation),"path_node_ids":route,"connections":ports,
            "name_source":name_source,"qa_flags":flags,"underground":false}));
    }
    Ok(
        json!({"schema_version":1,"branches":branches,"suppressed_mouth_way_ids":suppressed,"incomplete_side_paths":incomplete}),
    )
}
/// Read the retained graph directly, without serializing an intermediate request.
pub(crate) fn retained(
    data: &crate::pbf::Imported,
    state: &Value,
    path: &[Value],
    distances: &[Value],
    native: Option<&crate::graph::GraphResponse>,
) -> Result<Value, String> {
    use crate::model_branches::{array, id, memberships, number};
    let order = data.order.as_ref().ok_or("missing native dataset order")?;
    let ids = |values: &[Value]| values.iter().map(id).collect::<Result<Vec<_>, _>>();
    let path = ids(path)?;
    let mouth = *path.first().ok_or("empty branch path")?;
    let main: HashSet<_> = path.iter().copied().collect();
    let context = &state["terminal_context"];
    let parent_way_ids = if context.is_null() {
        Vec::new()
    } else {
        ids(array(
            context
                .get("all_parent_way_ids")
                .unwrap_or(&context["way_ids"]),
        )?)?
    };
    let main_way_ids = ids(array(&state["graph"]["main_way_ids"])?)?;
    let side_way_ids = ids(array(&state["side_stream_way_ids"])?)?;
    let transfer_way_ids = ids(array(&state["transfer_way_ids"])?)?;
    // classify() cannot select a way without contact with the main path.
    let excluded: HashSet<_> = main_way_ids
        .iter()
        .chain(&parent_way_ids)
        .chain(&side_way_ids)
        .chain(&transfer_way_ids)
        .copied()
        .collect();
    let ways: Vec<_> = order
        .ways
        .iter()
        .filter_map(|id| {
            let w = &data.ways[id];
            if excluded.contains(id) || !w.nodes.iter().any(|n| main.contains(n)) {
                return None;
            }
            Some(Way {
                id: *id,
                nodes: w.nodes.to_vec(),
                tags: w.tags.strings().collect(),
            })
        })
        .collect();
    let edges = if let Some(g) = native {
        // Only these ways can reach the missing-segment check. Preserve
        // all source IDs on shared edges and the original graph order.
        let candidates: HashSet<_> = ways.iter().map(|w| w.id).collect();
        g.edges
            .iter()
            .filter(|e| e.way_ids.iter().any(|id| candidates.contains(id)))
            .map(|e| Edge {
                a: e.nodes[0],
                b: e.nodes[1],
                way_ids: e.way_ids.clone(),
            })
            .collect()
    } else {
        array(&state["graph"]["edges"])?
            .iter()
            .map(|edge| {
                Ok(Edge {
                    a: id(&edge["nodes"][0])?,
                    b: id(&edge["nodes"][1])?,
                    way_ids: ids(array(&edge["way_ids"])?)?,
                })
            })
            .collect::<Result<Vec<_>, String>>()?
    };
    let mut membership = memberships(data)?;
    let memberships: HashMap<_, _> = ways
        .iter()
        .filter_map(|w| membership.remove(&w.id).map(|refs| (w.id, refs)))
        .collect();
    drop(membership);
    let needed: HashSet<_> = memberships.values().flatten().copied().collect();
    build_with(
        Request {
            schema_version: 42,
            memberships,
            edges,
            main_nodes: path.clone(),
            main_index: path
                .iter()
                .enumerate()
                .map(|(index, &node)| Index {
                    node,
                    index: index as i64,
                })
                .collect(),
            distances: path
                .iter()
                .zip(distances)
                .map(|(&node, d)| {
                    Ok(Distance {
                        node,
                        distance_m: number(d)?,
                    })
                })
                .collect::<Result<_, String>>()?,
            path,
            mouth,
            main_name: state["river_name"]
                .as_str()
                .ok_or("invalid branch river name")?
                .to_owned(),
            main_way_ids,
            parent_way_ids,
            side_way_ids,
            transfer_way_ids,
            nodes: Vec::new(),
            ways,
            relations: order
                .relations
                .iter()
                .filter(|id| needed.contains(*id))
                .map(|id| {
                    let r = &data.relations[id];
                    crate::way_metadata::Relation {
                        id: *id,
                        tags: r.tags.strings().collect(),
                    }
                })
                .collect(),
        },
        Some(data),
    )
}

pub fn run() -> Result<Value, String> {
    let request = crate::worker_protocol::read_request().map_err(|e| e.to_string())?;
    build(request)
}
